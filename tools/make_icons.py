#!/usr/bin/env python3
"""Generate UltimateBlocker's original shield icon set."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]


def cubic(p0, p1, p2, p3, steps=40):
    pts=[]
    for i in range(steps+1):
        t=i/steps; u=1-t
        x=u*u*u*p0[0]+3*u*u*t*p1[0]+3*u*t*t*p2[0]+t*t*t*p3[0]
        y=u*u*u*p0[1]+3*u*u*t*p1[1]+3*u*t*t*p2[1]+t*t*t*p3[1]
        pts.append((x,y))
    return pts

def shield_points(scale=1.0, inset=0.0):
    # 1024 design space. A smooth shield built from cubic Bézier segments.
    cx=512
    top=150+inset
    bottom=874-inset*0.7
    half=270-inset*0.75
    left=cx-half; right=cx+half
    shoulder=262+inset*0.35
    waist=565
    pts=[(cx,top)]
    pts += cubic((cx,top),(right-60,top+22),(right,shoulder-34),(right,shoulder),28)[1:]
    pts += cubic((right,shoulder),(right-8,waist),(right-48,700),(cx,bottom),58)[1:]
    pts += cubic((cx,bottom),(left+48,700),(left+8,waist),(left,shoulder),58)[1:]
    pts += cubic((left,shoulder),(left,shoulder-34),(left+60,top+22),(cx,top),28)[1:]
    return [(x/1024*scale,y/1024*scale) for x,y in pts]

def vertical_gradient(size, top, bottom):
    w,h=size
    im=Image.new('RGB',size)
    px=im.load()
    for y in range(h):
        t=y/max(1,h-1)
        col=tuple(round(top[i]*(1-t)+bottom[i]*t) for i in range(3))
        for x in range(w): px[x,y]=col
    return im.convert('RGBA')

def icon(size=1024, rounded=True):
    s=size
    bg=vertical_gradient((s,s),(7,24,54),(8,105,150))
    d=ImageDraw.Draw(bg)
    # soft cyan glow behind the shield
    glow=Image.new('RGBA',(s,s),(0,0,0,0))
    gd=ImageDraw.Draw(glow)
    gd.ellipse((s*.16,s*.12,s*.84,s*.90),fill=(22,211,238,72))
    glow=glow.filter(ImageFilter.GaussianBlur(s*.10))
    bg.alpha_composite(glow)
    # shield gradient masked by original shape
    mask=Image.new('L',(s,s),0)
    md=ImageDraw.Draw(mask)
    md.polygon(shield_points(s),fill=255)
    shield=vertical_gradient((s,s),(77,245,220),(22,132,230))
    shade=Image.new('RGBA',(s,s),(0,0,0,0))
    sd=ImageDraw.Draw(shade)
    sd.polygon(shield_points(s),fill=(255,255,255,0))
    bg.alpha_composite(Image.composite(shield,Image.new('RGBA',(s,s),(0,0,0,0)),mask))
    # inner depth
    inner_mask=Image.new('L',(s,s),0)
    imd=ImageDraw.Draw(inner_mask)
    imd.polygon(shield_points(s,inset=54),fill=95)
    inner=vertical_gradient((s,s),(255,255,255),(12,72,145))
    inner.putalpha(inner_mask)
    bg.alpha_composite(inner)
    # shield rim
    d=ImageDraw.Draw(bg)
    d.line(shield_points(s)+[shield_points(s)[0]],fill=(224,255,250,210),width=max(3,round(s*.014)),joint='curve')
    # lightning/ad-block bolt
    bolt=[(560*s/1024,290*s/1024),(424*s/1024,590*s/1024),(520*s/1024,590*s/1024),(468*s/1024,744*s/1024),(626*s/1024,472*s/1024),(526*s/1024,472*s/1024)]
    shadow=[(x+s*.012,y+s*.018) for x,y in bolt]
    d.polygon(shadow,fill=(3,25,48,105))
    d.polygon(bolt,fill=(255,255,255,245))
    # small blocked-ad dot row
    r=s*.025
    for i,x in enumerate([.41,.50,.59]):
        y=.805*s
        cx=x*s
        fill=(180,255,244,210) if i!=1 else (255,255,255,235)
        d.ellipse((cx-r,y-r,cx+r,y+r),fill=fill)
    return bg

def write_png(im,path):
    path.parent.mkdir(parents=True,exist_ok=True)
    im.save(path,optimize=True)

base=icon(1024)
# App icon and in-app logo.
write_png(base,ROOT/'App/Assets.xcassets/AppIcon.appiconset/ios-1024.png')
write_png(base,ROOT/'App/Assets.xcassets/Logo.imageset/logo.png')
# Keep the legacy mac slots, if present, consistently branded even though the project is iOS-only.
for name,size in {
 'mac-16@1x.png':16,'mac-16@2x.png':32,'mac-32@1x.png':32,'mac-32@2x.png':64,
 'mac-128@1x.png':128,'mac-128@2x.png':256,'mac-256@1x.png':256,'mac-256@2x.png':512,
 'mac-512@1x.png':512,'mac-512@2x.png':1024}.items():
    write_png(base.resize((size,size),Image.Resampling.LANCZOS),ROOT/'App/Assets.xcassets/AppIcon.appiconset'/name)
# Safari web extension icons.
for size in [48,96,128,256,512]:
    write_png(base.resize((size,size),Image.Resampling.LANCZOS),ROOT/f'Extensions/YouTube/Resources/icon-{size}.png')
print('icons generated')
