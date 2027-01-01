"""Read ruled tables by isolating cells before the second, local OCR pass."""
from statistics import median
import numpy as np
from PIL import Image
from .vision import tesseract, segments

def center(line):
    return round(median(w['y']+w['h']/2 for w in line))

def vertical(gray,start,height):
    a=np.array(gray.crop((0,start,gray.width,start+height)))<142
    y,x=np.where(a)
    allscores=[]
    slopes=np.arange(-.2,.21,.01)
    for m in slopes:
        offsets=np.rint(x-y*m).astype(int)
        scores=np.bincount(offsets.clip(0,gray.width-1),minlength=gray.width)
        allscores.append(scores)
    allscores=np.array(allscores)
    peak=allscores.max(axis=0)
    result=[]
    for left,right in segments(peak>height*.70):
        loc=np.unravel_index(allscores[:,left:right].argmax(),(len(slopes),right-left))
        x=loc[1]+left
        if not 3<x<gray.width-3:continue
        if result and x-result[-1][0]<15:continue
        result.append((x,slopes[loc[0]]))
    return result

def isolate(gray,lines,original=None,pad=3):
    if len(lines)<2:return
    y0=center(lines[0])
    step=center(lines[1])-y0
    if not 18<step<gray.height*.15:return
    borders=vertical(original or gray,y0,min(round(step*3.6),gray.height-y0))
    if len(borders)<8 or borders[-1][0]-borders[0][0]<gray.width*.6:return
    if any(x<20 and m<0 for x,m in borders):return
    if len(lines)>4 and abs(center(lines[-1])-y0)>step*6:return
    cuts=[]
    for words in lines:
        y=center(words)
        xs=[round(x+(y-y0)*m) for x,m in borders]
        if min(np.diff(xs))<12:return
        cuts.append(xs)
    widths=[max(xs[i+1]-xs[i] for xs in cuts) for i in range(len(borders)-1)]
    gap=round(step*.47)
    pitch=step+gap
    canvas=Image.new('L',(sum(widths)+gap*(len(widths)+1),pitch*len(lines)),255)
    bounds=[]
    for j,(line,xs) in enumerate(zip(lines,cuts)):
        y=center(line)
        px=gap
        for i,(x1,x2) in enumerate(zip(xs,xs[1:])):
            # A slight slope can shift the individual cell's baseline.
            local=[w['y']+w['h']/2 for w in line if x1<w['x']+w['w']/2<x2 and w['h']<step*.76 and abs(w['y']+w['h']/2-y)<step*.25]
            cy=round(median(local)) if local else y
            half=round(step*(.33 if not j else .36))
            tile=gray.crop((x1+pad,cy-half,x2-pad,cy+half))
            canvas.paste(tile,(px,j*pitch+pitch//2-half))
            if not j:bounds.append((px,px+widths[i]))
            px+=widths[i]+gap
    words=tesseract(canvas)
    matrix=[[[] for c in widths] for line in lines]
    for line in words:
        for w in line:
            j=int((w['y']+w['h']/2)//pitch)
            if j>=len(lines):continue
            for i,(l,r) in enumerate(bounds):
                if l-4<=w['x']+w['w']/2<r+4:
                    matrix[j][i].append(w)
    return matrix,cuts
