"""Validated cropping of query images. No upload is persisted."""
def detail(im,box):
    from PIL import Image
    if not (len(box)==4 and all(0<=v<=1 for v in box) and min(box[2]-box[0],box[3]-box[1])>=.06):raise ValueError('区域尺寸异常')
    return im.crop(tuple(round(a*z) for a,z in zip(box,im.size*2)))
def patch(raw,box):
    from studio.dino import rgb
    import io
    # In-memory pixels for a reproducible partial-observation stress test.
    f=io.BytesIO()
    detail(rgb(raw),box).save(f,'PNG')
    return f.getvalue()
