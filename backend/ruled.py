"""Read high-contrast screen grids and photographed ruled invoices by physical column."""
from statistics import median
import numpy as np
from PIL import Image
from . import grid, vision, headings

def screen_edges(a, y):
    edges=np.abs(np.diff(a[max(0,y-10):y+16],axis=1)).max(axis=2)>45
    edges=(edges.mean(axis=0)>.7).nonzero()[0]
    groups=np.split(edges,np.where(np.diff(edges)>6)[0]+1)
    return [(round((int(g[-1])+int(g[0])+1)/2) if i else int(g[-1])+1,0.) for i,g in enumerate(groups) if len(g)]

def tile(a,y,left,right,pitch,screen,heading):
    # Locate the text baseline within each cell to accommodate curved pages.
    half=round(pitch*(.82 if heading and screen else .65))
    l=left+(2 if screen else 3)
    r=right-(1 if screen else 3)
    top=max(0,y-half)
    patch=a[top:y+half+1,l:r]
    if screen and heading:
        patch=a[y-12:y+27,left+2:right-2]
    if patch.shape[1]<5 or patch.shape[0]<half+1 or not patch.size:return
    tone=patch.mean(2)
    bg=np.percentile(tone,65)
    if screen and heading and bg<120:
        ink=tone-np.percentile(tone,25)
    else:
        ink=bg-tone
    if not screen:
        ink-=np.maximum(0,patch[:,:,2]-patch[:,:,0]-6)*2
        # Suppress rules and pen strokes across a cell, keeping character stems.
        dark=ink>48
        extended=dark.copy()
        extended[1:] |= dark[:-1]
        extended[:-1] |= dark[1:]
        n=max(26,round(pitch*.9))
        long=np.cumsum(np.pad(extended, ((0,0),(1,0))),axis=1)
        yl,xl=np.where(long[:,n:]-long[:,:-n]>=n)
        for shift in range(n):
            ink[yl,xl+shift]=0
        mask=ink>48
        edge_cols=(mask.sum(0)>pitch*.56) & (np.minimum(np.arange(ink.shape[1]),np.arange(ink.shape[1])[::-1])<4)
        ink[:,edge_cols]=0
        for side in [ink,ink[:,::-1]]:
            if np.any(side[:,:2]>40) and not np.any(side[:,2:4]>40):side[:,:2]=0
    if not (screen and heading):
        mask=ink>55
        counts=mask.sum(axis=1)
        counts[counts>mask.shape[1]*.81]=0
        counts=np.minimum(counts, max(4, np.percentile(counts,65)*1.7))
        window=max(5,round(pitch*.46))
        mass=np.convolve(counts,np.ones(window),mode='same')
        mass=mass*(1-.5*np.abs(np.arange(len(mass))+top-y)/half)
        peak=half if screen else int(mass.argmax())
        if mass[peak] < 10:return
        dh=round(pitch*(.32 if screen else .30))
        ink=ink[max(0,peak-dh):peak+dh+1].copy()
        if not screen:
            for d in [ink,ink[:,::-1]]:
                for j in range(4):
                    if (d[:,j]>48).sum()>=len(d)*.67:d[:,j]=0
                for j in range(4):
                    if not (d[:,j]>48).any():
                        if (d[:,:j]>48).sum()<13:d[:,:j]=0
                        break
            # Remove residual dust, fragments of borders and thin isolated pen strokes.
            mask=ink>42
            for j,k in vision.segments(mask.any(0)):
                if k-j<3 and (j<4 or k>ink.shape[1]-4):
                    ink[:,j:k]=0
            mask=ink>42
            for j,k in vision.segments(mask.any(1)):
                if k-j<4: ink[j:k]=0
            mask=ink>45
            for j,k in vision.segments(mask.any(0)):
                if mask[:,j:k].any(1).sum()<5 and (j<=5 or k>=ink.shape[1]-5):
                    ink[:,j:k]=0
    pixels=np.clip(255-(ink-20)*2.45,0,255).astype('uint8')
    if np.sum(pixels<140)<7:return
    return Image.fromarray(pixels)

def mosaic(matrix):
    widths=[max([t.width for t in col if t]+[1]) for col in zip(*matrix)]
    h=max([t.height for row in matrix for t in row if t]+[12])
    gap=max(25,h)
    stride=h+gap
    result=[[[] for _ in widths] for _ in matrix]
    canvas=Image.new('L',(sum(widths)+(len(widths)+1)*gap,stride*len(matrix)),255)
    centers=[]
    for i,row in enumerate(matrix):
        x=gap
        for j,(w,t) in enumerate(zip(widths,row)):
            if i==0: centers.append((x,x+w))
            if t:canvas.paste(t,(x,(i*stride)+(stride-t.height)//2))
            x+=w+gap

    scale=3 if h<40 else 2
    image=canvas.resize((canvas.width*scale,canvas.height*scale),Image.Resampling.LANCZOS)
    for line in vision.tesseract(image):
        for w in line:
            i=int((w['y']+w['h']/2)/(stride*scale))
            if i>=len(matrix):continue
            x=(w['x']+w['w']/2)/scale
            for j,(left,right) in enumerate(centers):
                if left-4<=x<=right+4:
                    result[i][j].append(w)
                    break
    return result

def read(im,head,items,screen):
    if len(items)<2 or len(items)>40:return
    y=grid.center(head)
    a=np.asarray(im,dtype=np.int16)
    centers=[grid.center(line) for line in items]
    pitch=float(median(np.diff(centers)))
    if not 16<=pitch<=85:return
    if screen:
        edges=screen_edges(a,y)
    else:
        edges=grid.vertical(im.convert('L'),y,min(round(pitch*10),im.height-y))
    if not 8<=len(edges)<=35 or edges[-1][0]-edges[0][0]<im.width*.55:return
    cuts=[[int(round(x+(cy-y)*s)) for x,s in edges] for cy in [y,*centers]]
    if any(min(np.diff(xs))<11 or xs[0]<0 or xs[-1]>im.width for xs in cuts):return
    head_tiles=[tile(a,y,l,r,pitch,screen,True) for l,r in zip(cuts[0],cuts[0][1:])]
    head_cells=mosaic([head_tiles])[0]
    names=[' '.join(w['t'] for w in cell) for cell in head_cells]
    layout=headings.specs(names,cuts[0])
    fields={c['key'] for c in layout if c['key'] in headings.FIELDS}
    if len(fields)<6 or 'name' not in fields or 'qty' not in fields:return
    if screen and not names[-1] and cuts[0][-1]-cuts[0][-2]<pitch:
        layout.pop()
    # Find the names of columns before reading the data inside them.
    tiles=[[tile(a,cy,l,r,pitch,screen,False) for l,r in zip(xs,xs[1:])] for cy,xs in zip(centers,cuts[1:])]
    matrix=[]
    for i in range(0,len(tiles),8):
        matrix.extend(mosaic(tiles[i:i+8]))
    for j,spec in enumerate(layout):
        key=spec['key']
        cells=[r[j] for r in tiles]
        if not any(cells):continue
        if screen and key=='rpl':
            for i,cell in enumerate(cells):
                matrix[i][j]=checkbox(cell)
        elif key in ('name','pack','batch','mrp','discount','item_code') or (screen and key in ('cgst','sgst','igst','scd','old_mrp','rate','sale_rate')):
            for i,words in enumerate(column(cells,key)):
                if words:matrix[i][j]=words
    return matrix,layout,cuts

def checkbox(cell):
    if cell is None:return []
    a=np.asarray(cell)
    h,w=a.shape
    mid=a[h//3:2*h//3,w//3:2*w//3]
    if h<10 or w<10 or not mid.size:return []
    edge=np.r_[a[:,:w//3].ravel(),a[:,2*w//3:].ravel()]
    if (edge<190).mean()>.11 and mid.mean()>218:
        return [dict(t='Unchecked',c=65)]
    # A mark, focus rectangle or other artifact needs a human check.
    return [dict(t='?',c=0)]

def column(cells,key):
    # OCR a vertical strip to avoid merging neighbouring codes and currency.
    height=max(t.height for t in cells if t)+20
    width=max(t.width for t in cells if t)+30
    canvas=Image.new('L',(width,height*len(cells)),255)
    for i,t in enumerate(cells):
        if t:canvas.paste(t,(10,i*height+10))
    chars=''
    if key in ('batch','pack','item_code'):chars='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-./'
    if key in ('discount','mrp','old_mrp','cgst','sgst','igst','scd','rate','sale_rate'):chars='0123456789.'
    lines=vision.tesseract(canvas.resize((2*width,2*canvas.height),Image.Resampling.LANCZOS),6,chars)
    result=[[] for _ in cells]
    for line in lines:
        for word in line:
            i=int((word['y']+word['h']/2)/(height*2))
            if i<len(cells) and cells[i]:result[i].append(word)
    return result
