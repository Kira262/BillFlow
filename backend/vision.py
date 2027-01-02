"""Local image normalization, deskewing and OCR. Coordinates refer to displayed page."""
from __future__ import annotations
import csv, os, io, shutil, subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps, ImageFilter

class ImageQualityError(ValueError):
    pass

def engine():
    paths=[os.environ.get('BILLFLOW_TESSERACT'),shutil.which('tesseract')]
    for var in ['ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA']:
        if os.environ.get(var):
            root=Path(os.environ[var])
            paths += [root/'Tesseract-OCR'/'tesseract.exe',root/'Programs'/'Tesseract-OCR'/'tesseract.exe']
    return next((str(x) for x in paths if x and Path(x).is_file()),None)

def read_image(raw,turn=0):
    try:
        im=Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP'])
        if im.width*im.height>55_000_000:
            raise ImageQualityError('Choose a photo under 55 megapixels.')
        if min(im.size)<120 or max(im.size)<1600:
            raise ImageQualityError('Photo too small. Retake the photo or use a higher-resolution image with at least 1,600 px on the long side and 120 px on the short side.')
        im.draft('RGB',(2600,2600))
        im=ImageOps.exif_transpose(im)
        if im.mode in ['RGBA','LA','P']:
            a=im.convert('RGBA')
            im=Image.alpha_composite(Image.new('RGBA',a.size,'white'),a)
        im=im.convert('RGB')
        im.thumbnail((3100,3100),Image.Resampling.LANCZOS)
        if turn:im=im.rotate(-90*turn,expand=True)
        return im
    except (OSError,Image.DecompressionBombError) as exc:
        raise ValueError('Unreadable image. Use a JPG, PNG or WebP photo.') from exc

def deskew_angle(im):
    # Search for the angle at which horizontal text and rules concentrate.
    gray=im.convert('L')
    gray.thumbnail((1000,1050))
    g=np.asarray(gray,dtype=np.int16)
    bg=np.asarray(gray.filter(ImageFilter.BoxBlur(5)),dtype=np.int16)
    mask=(bg-g>32)&(bg>75)
    y,x=np.where(mask)
    if len(x)<250:return 0.
    stride=max(1,len(x)//65000)
    y,x=y[::stride],x[::stride]
    def score(deg):
        idx=np.rint(y-np.tan(np.radians(deg))*x).astype(int)
        sums=np.bincount(idx-idx.min()).astype(float)
        # Cap the impact of long rules near the edges.
        return np.square(np.minimum(sums,gray.width*.40/stride)).sum()
    best=max(np.arange(-10,10.1,.25),key=score)
    fine=float(max(np.arange(best-.25,best+.26,.05),key=score))
    return round(fine,2) if abs(fine)>.12 and score(fine)>score(0)*1.025 else 0.

def normalize(im):
    gray=im.convert('L')
    a=np.asarray(gray,dtype=np.int16)
    bg=np.asarray(gray.filter(ImageFilter.BoxBlur(max(12,im.width//75))),dtype=np.int16)
    adjusted=np.clip(255-2.2*(bg-a),0,255).astype(np.uint8)
    adjusted[bg<55]=255
    return Image.fromarray(adjusted)

def segments(mask):
    steps=np.diff(np.r_[0,mask.astype(int),0])
    return zip(np.where(steps==1)[0],np.where(steps==-1)[0])

def clean_lines(im):
    # Count nearby ink on either side of each point along the stroke.
    a=np.array(im)
    for data in [a,a.T]:
        h,w=data.shape
        radius=max(18,int(h*.025))
        dark=data<145
        dil=dark.copy()
        for dx in [1,2]:
            dil[:,dx:] |= dark[:,:-dx]
            dil[:,:-dx] |= dark[:,dx:]
        acc=np.pad(np.cumsum(dil,axis=0,dtype=np.int32),((1,0),(0,0)))
        lines=np.zeros_like(dark)
        lines[radius:-radius]=(acc[2*radius+1:]-acc[:-2*radius-1])>radius*1.91
        core=lines & dark
        for dx in [1,2]:
            core[:,dx:] |= lines[:,:-dx] & dark[:,dx:]
            core[:,:-dx] |= lines[:,dx:] & dark[:,:-dx]
        data[core]=255
    return Image.fromarray(a)

def tesseract(im,psm=6,chars=''):
    binary=engine()
    if not binary:raise ValueError('Tesseract not found. Run Setup.cmd, then restart.')
    buf=io.BytesIO()
    im.save(buf,format='PNG',compress_level=1)
    try:
        result=subprocess.run([binary,'stdin','stdout','-l','eng','--dpi','300','--psm',str(psm),*(['-c','tessedit_char_whitelist='+chars] if chars else []),'tsv'],
          input=buf.getvalue(),capture_output=True,timeout=75,env={**os.environ,'OMP_THREAD_LIMIT':'1'},
          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as exc:raise ValueError('OCR timed out. Crop the photo or use a smaller copy.') from exc
    if result.returncode:raise ValueError('OCR failed. Check that Tesseract 5 and English language data are installed.')
    groups={}
    for r in csv.DictReader(io.StringIO(result.stdout.decode('utf8','replace')),delimiter='\t',quoting=csv.QUOTE_NONE):
        text=(r['text'] or '').strip()
        if r['level']!='5' or not text:continue
        x,y,w,h=map(int,(r['left'],r['top'],r['width'],r['height']))
        key=tuple(r[k] for k in ('block_num','par_num','line_num'))
        groups.setdefault(key,[]).append(dict(x=x,y=y,w=w,h=h,t=text,c=int(float(r['conf']))))
    return list(groups.values())

def rules(im):
    a=np.array(im)
    for data in [a,a.T]:
        h,w=data.shape
        # Detect rules of varying slant via local support along a narrow line segment.
        step=max(6,round(min(h,w)/180))
        dark=data<155
        dil=dark.copy()
        dil[:,1:] |= dark[:,:-1]
        dil[:,:-1] |= dark[:,1:]
        center=dark[step*4:-step*4,5:-5]
        lines=np.zeros_like(dark)
        for slope in [-1,0,1]:
            count=np.zeros_like(center,dtype=np.uint8)
            for k in range(-4,5):
                y=(4+k)*step
                x=5+slope*k
                count+=dil[y:y+len(center),x:x+center.shape[1]]
            lines[step*4:-step*4,5:-5]|=(count>=8)&center
        grow=lines.copy()
        for shift in (step,step*2,step*3):
            grow[shift:] |= lines[:-shift]
            grow[:-shift] |= lines[shift:]
        for dx in [1,2,3]:
            grow[:,dx:] |= lines[:,:-dx]
            grow[:,:-dx] |= lines[:,dx:]
        data[grow]=255
    return Image.fromarray(a)
