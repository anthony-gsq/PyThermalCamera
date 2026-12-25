#!/usr/bin/env python3
'''
Les Wright 21 June 2023
https://youtube.com/leslaboratory
A Python program to read, parse and display thermal data from the Topdon TC001 Thermal camera!
'''
print('Les Wright 21 June 2023')
print('https://youtube.com/leslaboratory')
print('A Python program to read, parse and display thermal data from the Topdon TC001 Thermal camera!')
print('')
print('Tested on Debian all features are working correctly')
print('This will work on the Pi However a number of workarounds are implemented!')
print('Seemingly there are bugs in the compiled version of cv2 that ships with the Pi!')
print('')
print('Key Bindings:')
print('')
print('a z: Increase/Decrease Blur')
print('s x: Floating High and Low Temp Label Threshold')
print('d c: Change Interpolated scale Note: This will not change the window size on the Pi')
print('f v: Contrast')
print('w : Toggle fullscreen (note going back to windowed does not seem to work on the Pi!)')
print('q : Quit (closing the window also quits)')
print('r t: Record and Stop')
print('p : Snapshot')
print('m : Cycle through ColorMaps')
print('h : Toggle HUD')
print('o 8: Rotate 90 degrees clockwise')

import cv2
import numpy as np
import argparse
import time
import io
import glob
import os

#We need to know if we are running on the Pi, because openCV behaves a little oddly on all the builds!
#https://raspberrypi.stackexchange.com/questions/5100/detect-that-a-python-program-is-running-on-the-pi
def is_raspberrypi():
    try:
        with io.open('/sys/firmware/devicetree/base/model', 'r') as m:
            if 'raspberry pi' in m.read().lower(): return True
    except Exception: pass
    return False

isPi = is_raspberrypi()

#Temperature labels: bigger, with a thick black outline so they read on any colour
tempFont = cv2.FONT_HERSHEY_SIMPLEX
tempFontScale = 0.7
def drawTemp(img, text, x, y):
	(tw, th), base = cv2.getTextSize(text, tempFont, tempFontScale, 2)
	h, w = img.shape[:2]
	if x + tw > w - 2: #keep the label on screen: put it on the left of its point instead
		x = x - tw - 20
	x = max(2, x)
	y = min(max(th + 2, y), h - base - 2)
	cv2.putText(img, text, (x, y), tempFont, tempFontScale, (0, 0, 0), 5, cv2.LINE_AA)
	cv2.putText(img, text, (x, y), tempFont, tempFontScale, (0, 255, 255), 2, cv2.LINE_AA)

#Known thermal cameras, by USB vendor:product id
knownCameras = {
	('3474', '4321'): 'AMPBANK M256',
	('0bda', '5830'): 'Topdon TC001 / InfiRay P2 Pro',
	('0bda', '5840'): 'Topdon TC001',
}

#Return (device number, name) of the first known thermal camera, or (None, None)
def findCamera():
	nodes = glob.glob('/dev/video[0-9]*')
	nodes.sort(key=lambda node: int(node[len('/dev/video'):]))
	for node in nodes:
		name = os.path.basename(node)
		#Each camera has a capture node (index 0) and a metadata node; skip the metadata one
		try:
			with open('/sys/class/video4linux/'+name+'/index') as f:
				if f.read().strip() != '0':
					continue
		except Exception:
			pass
		#Walk up from the video node to the USB device to read its ids
		path = os.path.realpath('/sys/class/video4linux/'+name+'/device')
		for i in range(4):
			try:
				with open(os.path.join(path, 'idVendor')) as v, open(os.path.join(path, 'idProduct')) as p:
					ids = (v.read().strip().lower(), p.read().strip().lower())
			except Exception:
				path = os.path.dirname(path)
				continue
			if ids in knownCameras:
				return int(name[len('video'):]), knownCameras[ids]
			break
	return None, None

parser = argparse.ArgumentParser()
parser.add_argument("--rotate", type=int, default=0, choices=[0, 90, 180, 270], help="Rotate the display clockwise by this many degrees (o or 8 rotates while running)")
parser.add_argument("--device", type=int, default=None, help="Video Device number e.g. 0, use v4l2-ctl --list-devices (default: find a TC001 or M256 automatically)")
args = parser.parse_args()
	
if args.device is not None:
	dev = args.device
else:
	dev, camName = findCamera()
	if dev is None:
		print('No TC001 or M256 found by USB id, trying /dev/video0 (use --device to choose another)')
		dev = 0
	else:
		print('Found '+camName+' at /dev/video'+str(dev))
	
#init video (a function, so the camera can be reopened if it is unplugged and plugged back in)
def openCamera(dev):
	cap = cv2.VideoCapture('/dev/video'+str(dev), cv2.CAP_V4L)
	#cap = cv2.VideoCapture(0)
	#pull in the video but do NOT automatically convert to RGB, else it breaks the temperature data!
	#https://stackoverflow.com/questions/63108721/opencv-setting-videocap-property-to-cap-prop-convert-rgb-generates-weird-boolean
	if isPi == True:
		cap.set(cv2.CAP_PROP_CONVERT_RGB, 0.0)
	else:
		cap.set(cv2.CAP_PROP_CONVERT_RGB, 0.0) #newer OpenCV requires a number, not False

	#The AMPBANK M256 offers YUYV 256x194 and 256x386 and may start in the 194-row mode.
	#Ask for 256x386 unless the camera is already in the TC001's 256x384 mode.
	if int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) != 384:
		cap.set(cv2.CAP_PROP_FRAME_WIDTH, 256)
		cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 386)
	return cap

cap = openCamera(dev)

#256x192 General settings
width = 256 #Sensor width
height = 192 #sensor height
rotation = args.rotate//90 #quarter turns clockwise
if rotation % 2 == 1: #portrait, swap the displayed width and height
	width,height = height,width
scale = 3 #scale multiplier
newWidth = width*scale 
newHeight = height*scale
alpha = 1.0 # Contrast control (1.0-3.0)
colormap = 0
font=cv2.FONT_HERSHEY_SIMPLEX
dispFullscreen = False
cv2.namedWindow('Thermal',cv2.WINDOW_GUI_NORMAL)
cv2.resizeWindow('Thermal', newWidth,newHeight)
rad = 0 #blur radius
threshold = 2
hud = True
recording = False
canDetectClose = False #set once the window reports itself visible
elapsed = "00:00:00"
snaptime = "None"

def rec():
	now = time.strftime("%Y%m%d--%H%M%S")
	#do NOT use mp4 here, it is flakey!
	videoOut = cv2.VideoWriter(now+'output.avi', cv2.VideoWriter_fourcc(*'XVID'),25, (newWidth,newHeight))
	return(videoOut)

#True once the window has been closed, if this OpenCV build can tell (some report -1 for this
#property, and Qt builds raise an error once the window is gone)
def windowClosed():
	global canDetectClose
	try:
		visible = cv2.getWindowProperty('Thermal', cv2.WND_PROP_VISIBLE)
	except cv2.error:
		visible = 0
	if visible >= 1:
		canDetectClose = True
		return False
	return canDetectClose

def snapshot(heatmap):
	#I would put colons in here, but it Win throws a fit if you try and open them!
	now = time.strftime("%Y%m%d-%H%M%S") 
	snaptime = time.strftime("%H:%M:%S")
	cv2.imwrite("TC001"+now+".png", heatmap)
	return snaptime
 

cameraLost = False
heatmap = None
while True:
	# Capture frame-by-frame
	if cap.isOpened():
		ret, frame = cap.read()
	else:
		ret = False
	if ret == False:
		#camera unplugged or not responding: keep the window responsive and try to reconnect every second
		#(previously the loop spun here at full CPU with the window frozen and q not working)
		if cameraLost == False:
			print('Camera not responding, trying to reconnect every second (q to quit)')
			cameraLost = True
		if heatmap is not None:
			lost = heatmap.copy()
			drawTemp(lost, 'Camera disconnected - reconnecting...', 10, lost.shape[0]//2)
			cv2.imshow('Thermal',lost)
		keyPress = cv2.waitKey(1000)
		if keyPress == ord('q') or windowClosed():
			break
		cap.release()
		if args.device is None: #it may come back under a different device number
			found, camName = findCamera()
			if found is not None:
				dev = found
		cap = openCamera(dev)
		continue
	if cameraLost == True:
		print('Camera reconnected')
		cameraLost = False
	if ret == True:
		if frame.shape[0] == 386:
			#AMPBANK M256 (USB 3474:4321): 192 image rows, 2 info rows, then 192 temperature rows
			imdata = frame[0:192]
			thdata = frame[194:386]
		else:
			#Topdon TC001 / InfiRay P2 Pro: 192 image rows, then 192 temperature rows
			imdata,thdata = np.array_split(frame, 2)
		#now parse the data from the bottom frame and convert to temp!
		#https://www.eevblog.com/forum/thermal-imaging/infiray-and-their-p2-pro-discussion/200/
		#Huge props to LeoDJ for figuring out how the data is stored and how to compute temp from it.
		#grab data from the center pixel...
		hi = int(thdata[96][128][0])
		lo = int(thdata[96][128][1])
		#print(hi,lo)
		lo = lo*256
		rawtemp = hi+lo
		#print(rawtemp)
		temp = (rawtemp/64)-273.15
		#one decimal: the sensor resolves ~0.04 C differences, but absolute accuracy is only about +/-2 C,
		#so a second decimal would just be noise
		temp = round(temp,1)
		#print(temp)
		#break

		#rotate the temperature data to match the displayed image (centre was read above, unrotated)
		if rotation:
			thdata = np.rot90(thdata, -rotation)

		#combine the two bytes of every pixel into its full 16-bit value (Kelvin x 64), so max/min/avg
		#use the whole temperature, not just the high byte (one high-byte step is 4 degrees)
		rawdata = thdata[...,0].astype(np.uint16) | (thdata[...,1].astype(np.uint16) << 8)

		#find the max temperature in the frame
		posmax = rawdata.argmax()
		#since argmax returns a linear index, convert back to row and col
		mcol,mrow = divmod(posmax,width)
		maxtemp = (int(rawdata[mcol][mrow])/64)-273.15
		maxtemp = round(maxtemp,1)

		#find the lowest temperature in the frame
		posmin = rawdata.argmin()
		lcol,lrow = divmod(posmin,width)
		mintemp = (int(rawdata[lcol][lrow])/64)-273.15
		mintemp = round(mintemp,1)

		#find the average temperature in the frame
		avgtemp = (rawdata.mean()/64)-273.15
		avgtemp = round(avgtemp,1)

		

		# Convert the real image to RGB
		bgr = cv2.cvtColor(imdata,  cv2.COLOR_YUV2BGR_YUYV)
		if rotation: #rotate after colour conversion, YUYV pixel pairs can't be rotated
			bgr = np.ascontiguousarray(np.rot90(bgr, -rotation))
		#Contrast
		bgr = cv2.convertScaleAbs(bgr, alpha=alpha)#Contrast
		#linear interpolate, upscale and blur
		#(linear rather than bicubic: bicubic overshoots at sharp edges, making hot edges look hotter
		#and their surroundings colder than they are; linear never invents colours)
		bgr = cv2.resize(bgr,(newWidth,newHeight),interpolation=cv2.INTER_LINEAR)#Scale up!
		if rad>0:
			bgr = cv2.blur(bgr,(rad,rad))

		#apply colormap
		if colormap == 0:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_JET)
			cmapText = 'Jet'
		if colormap == 1:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_HOT)
			cmapText = 'Hot'
		if colormap == 2:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_MAGMA)
			cmapText = 'Magma'
		if colormap == 3:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_INFERNO)
			cmapText = 'Inferno'
		if colormap == 4:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_PLASMA)
			cmapText = 'Plasma'
		if colormap == 5:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_BONE)
			cmapText = 'Bone'
		if colormap == 6:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_SPRING)
			cmapText = 'Spring'
		if colormap == 7:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_AUTUMN)
			cmapText = 'Autumn'
		if colormap == 8:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_VIRIDIS)
			cmapText = 'Viridis'
		if colormap == 9:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_PARULA)
			cmapText = 'Parula'
		if colormap == 10:
			heatmap = cv2.applyColorMap(bgr, cv2.COLORMAP_RAINBOW)
			heatmap = cv2.cvtColor(heatmap, cv2.COLOR_BGR2RGB)
			cmapText = 'Inv Rainbow'

		#print(heatmap.shape)

		# draw crosshairs
		cv2.line(heatmap,(int(newWidth/2),int(newHeight/2)+20),\
		(int(newWidth/2),int(newHeight/2)-20),(255,255,255),2) #vline
		cv2.line(heatmap,(int(newWidth/2)+20,int(newHeight/2)),\
		(int(newWidth/2)-20,int(newHeight/2)),(255,255,255),2) #hline

		cv2.line(heatmap,(int(newWidth/2),int(newHeight/2)+20),\
		(int(newWidth/2),int(newHeight/2)-20),(0,0,0),1) #vline
		cv2.line(heatmap,(int(newWidth/2)+20,int(newHeight/2)),\
		(int(newWidth/2)-20,int(newHeight/2)),(0,0,0),1) #hline
		#show temp
		drawTemp(heatmap, str(temp)+' C', int(newWidth/2)+10, int(newHeight/2)-10)

		if hud==True:
			# display black box for our data
			cv2.rectangle(heatmap, (0, 0),(160, 120), (0,0,0), -1)
			# put text in the box
			cv2.putText(heatmap,'Avg Temp: '+str(avgtemp)+' C', (10, 14),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)

			cv2.putText(heatmap,'Label Threshold: '+str(threshold)+' C', (10, 28),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)

			cv2.putText(heatmap,'Colormap: '+cmapText, (10, 42),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)

			cv2.putText(heatmap,'Blur: '+str(rad)+' ', (10, 56),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)

			cv2.putText(heatmap,'Scaling: '+str(scale)+' ', (10, 70),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)

			cv2.putText(heatmap,'Contrast: '+str(alpha)+' ', (10, 84),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)


			cv2.putText(heatmap,'Snapshot: '+snaptime+' ', (10, 98),\
			cv2.FONT_HERSHEY_SIMPLEX, 0.4,(0, 255, 255), 1, cv2.LINE_AA)

			if recording == False:
				cv2.putText(heatmap,'Recording: '+elapsed, (10, 112),\
				cv2.FONT_HERSHEY_SIMPLEX, 0.4,(200, 200, 200), 1, cv2.LINE_AA)
			if recording == True:
				cv2.putText(heatmap,'Recording: '+elapsed, (10, 112),\
				cv2.FONT_HERSHEY_SIMPLEX, 0.4,(40, 40, 255), 1, cv2.LINE_AA)
		
		#Yeah, this looks like we can probably do this next bit more efficiently!
		#display floating max temp
		if maxtemp > avgtemp+threshold:
			cv2.circle(heatmap, (mrow*scale, mcol*scale), 5, (0,0,0), 2)
			cv2.circle(heatmap, (mrow*scale, mcol*scale), 5, (0,0,255), -1)
			drawTemp(heatmap, str(maxtemp)+' C', (mrow*scale)+10, (mcol*scale)+8)

		#display floating min temp
		if mintemp < avgtemp-threshold:
			cv2.circle(heatmap, (lrow*scale, lcol*scale), 5, (0,0,0), 2)
			cv2.circle(heatmap, (lrow*scale, lcol*scale), 5, (255,0,0), -1)
			drawTemp(heatmap, str(mintemp)+' C', (lrow*scale)+10, (lcol*scale)+8)

		#display image
		cv2.imshow('Thermal',heatmap)

		if recording == True:
			elapsed = (time.time() - start)
			elapsed = time.strftime("%H:%M:%S", time.gmtime(elapsed)) 
			#print(elapsed)
			videoOut.write(heatmap)
		
		keyPress = cv2.waitKey(1)
		if keyPress == ord('a'): #Increase blur radius
			rad += 1
		if keyPress == ord('z'): #Decrease blur radius
			rad -= 1
			if rad <= 0:
				rad = 0

		if keyPress == ord('s'): #Increase threshold
			threshold += 1
		if keyPress == ord('x'): #Decrease threashold
			threshold -= 1
			if threshold <= 0:
				threshold = 0

		if keyPress == ord('d'): #Increase scale
			scale += 1
			if scale >=5:
				scale = 5
			newWidth = width*scale
			newHeight = height*scale
			if dispFullscreen == False and isPi == False:
				cv2.resizeWindow('Thermal', newWidth,newHeight)
		if keyPress == ord('c'): #Decrease scale
			scale -= 1
			if scale <= 1:
				scale = 1
			newWidth = width*scale
			newHeight = height*scale
			if dispFullscreen == False and isPi == False:
				cv2.resizeWindow('Thermal', newWidth,newHeight)

		if keyPress == ord('w') and dispFullscreen == False: #w toggles fullscreen: enable
			dispFullscreen = True
			cv2.namedWindow('Thermal',cv2.WND_PROP_FULLSCREEN)
			cv2.setWindowProperty('Thermal',cv2.WND_PROP_FULLSCREEN,cv2.WINDOW_FULLSCREEN)
		elif keyPress == ord('w'): #w toggles fullscreen: disable
			dispFullscreen = False
			cv2.namedWindow('Thermal',cv2.WINDOW_GUI_NORMAL)
			cv2.setWindowProperty('Thermal',cv2.WND_PROP_AUTOSIZE,cv2.WINDOW_GUI_NORMAL)
			cv2.resizeWindow('Thermal', newWidth,newHeight)

		if keyPress == ord('f'): #contrast+
			alpha += 0.1
			alpha = round(alpha,1)#fix round error
			if alpha >= 3.0:
				alpha=3.0
		if keyPress == ord('v'): #contrast-
			alpha -= 0.1
			alpha = round(alpha,1)#fix round error
			if alpha<=0:
				alpha = 0.0


		if keyPress == ord('h'):
			if hud==True:
				hud=False
			elif hud==False:
				hud=True

		if keyPress == ord('m'): #m to cycle through color maps
			colormap += 1
			if colormap == 11:
				colormap = 0

		if keyPress == ord('o') or keyPress == ord('8'): #o or 8 to rotate 90 degrees clockwise (Qt builds of OpenCV never report a capital R)
			if recording == True:
				print('Stop recording (t) before rotating')
			else:
				rotation = (rotation + 1) % 4
				width,height = height,width
				newWidth = width*scale
				newHeight = height*scale
				if dispFullscreen == False and isPi == False:
					cv2.resizeWindow('Thermal', newWidth,newHeight)

		if keyPress == ord('r') and recording == False: #r to start reording
			videoOut = rec()
			recording = True
			start = time.time()
		if keyPress == ord('t') and recording == True: #t to finish recording
			videoOut.release() #finalise the file, otherwise the .avi may be unplayable
			recording = False
			elapsed = "00:00:00"

		if keyPress == ord('p'): #f to finish reording
			snaptime = snapshot(heatmap)

		if keyPress == ord('q'): #q to quit
			break

		#quit when the window is closed
		if windowClosed():
			break


#finalise a recording that was still running when the program stopped
if recording == True:
	videoOut.release()
cap.release()
cv2.destroyAllWindows()
