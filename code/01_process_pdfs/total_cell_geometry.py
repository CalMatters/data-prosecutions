"""Raster-border fallback for the final amount cell on scanned Form 1As.

Uses numpy/Pillow (already dependencies of pandas/pdfplumber), not a new OCR
engine. Geometry comes from the image; values still come from OCR words.
"""
import math
import numpy as np
from PIL import Image


def groups(indices):
    out=[]
    for i in indices:
        if not out or i>out[-1][-1]+1: out.append([int(i)])
        else: out[-1].append(int(i))
    return [int(round(sum(g)/len(g))) for g in out]


def detect_cell(page, form):
    """Return selected OCR text and geometry; reject absent/ambiguous borders.

    The header only limits the search area. Actual borders determine the cell;
    there is no assumed total-row y position and no lowest-number heuristic.
    """
    scale=form.scale
    bounds=(max(0,form.left-30*scale), max(0,form.header_y+360*scale),
            min(page.width,form.right+30*scale), page.height-5)
    if bounds[2]<=bounds[0] or bounds[3]<=bounds[1]:
        raise ValueError('Invalid lower-form image bounds')
    # Render the original page so image and OCR coordinate systems coincide.
    image=page.to_image(resolution=144).original.convert('L')
    sx,sy=image.width/page.width,image.height/page.height
    pixel_box=(int(bounds[0]*sx),int(bounds[1]*sy),int(bounds[2]*sx),int(bounds[3]*sy))
    crop=image.crop(pixel_box)
    # Estimate skew from long horizontal rules. Text cannot normally cover
    # 65% of a row; maximize the strongest rule rather than text baselines.
    best=None
    for angle in np.arange(-4,4.001,.25):
        rotated=crop.rotate(float(angle),resample=Image.Resampling.BILINEAR,fillcolor=255)
        dark=np.asarray(rotated)<180
        coverage=dark.mean(axis=1)
        score=float(np.sort(coverage)[-8:].sum())
        if best is None or score>best[0]: best=(score,float(angle),dark)
    _,angle,dark=best
    horizontal=groups(np.flatnonzero(dark.mean(axis=1)>.65))
    if len(horizontal)<3: raise ValueError('Too few continuous horizontal borders')
    bottom=horizontal[-1]; top=horizontal[-2]
    if not 8*sy*scale <= bottom-top <= 30*sy*scale:
        raise ValueError('Final cell height outside supported range')
    # Vertical rules must span multiple lower rows, not just digit strokes.
    start=max(0,bottom-int(65*sy*scale))
    vertical=groups(np.flatnonzero(dark[start:bottom-2].mean(axis=0)>.65))
    cx,cy=crop.width/2,crop.height/2
    theta=math.radians(angle); c,s=math.cos(theta),math.sin(theta)
    def transform(x,y):
        x=x*sx-pixel_box[0];y=y*sy-pixel_box[1]
        return c*(x-cx)+s*(y-cy)+cx,-s*(x-cx)+c*(y-cy)+cy
    expected_right=transform(form.right,form.header_y+550*scale)[0]
    rights=[x for x in vertical if abs(x-expected_right)<30*sx*scale]
    if len(rights)!=1: raise ValueError('Right form border missing or ambiguous')
    right=rights[0]
    lefts=[x for x in vertical if 35*sx*scale<right-x<90*sx*scale]
    if len(lefts)!=1: raise ValueError('Final amount column border missing or ambiguous')
    left=lefts[0]
    # A missing bottom rule must not make the preceding row look like a total.
    # The outside vertical border must terminate at the selected bottom rule.
    below=dark[bottom+4:min(dark.shape[0],bottom+int(10*sy)),max(0,right-2):right+3]
    if below.size==0 or below.mean()>.3:
        raise ValueError('Right border continues below selected cell')
    selected=[]
    for w in form.words:
        x,y=transform((w['x0']+w['x1'])/2,(w['top']+w['bottom'])/2)
        if left+2<x<right-2 and top+2<y<bottom-2:
            selected.append((x,w['text']))
    raw=' '.join(t for _,t in sorted(selected))
    return raw, {'angle_degrees':angle,'image_cell':[left,top,right,bottom],
                 'pixel_crop':list(pixel_box),'render_scale':[sx,sy]}
