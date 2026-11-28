from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from io import BytesIO
from pathlib import Path
from collections import OrderedDict,deque
import threading
import time
from PIL import Image,ImageOps,ImageEnhance
import numpy as np

_opencv_configured=False
def configure_opencv_threads(count:int|None=None):
    """Bound native workers for LCD-sized operations; override remains explicit."""
    global _opencv_configured
    import os,cv2
    selected=max(1,int(count if count is not None else os.environ.get("ONI_LCD_OPENCV_THREADS","1")))
    cv2.setNumThreads(selected);_opencv_configured=True;return selected

QUALITY_PROFILES={"Quality":95,"Balanced":88,"Performance":75,"Extreme FPS":45}

class FitMode(str,Enum): FIT="Fit";FILL="Fill";STRETCH="Stretch";CROP="Crop";CENTER="Center"

@dataclass(frozen=True)
class PreparedImage:
    canvas:Image.Image|None;jpeg:bytes;source:Path|None;mode:FitMode;rotation:int

@dataclass(frozen=True)
class CachedOverlay:
    image:Image.Image
    premultiplied_bgr:object
    inverse_alpha:object

class Pid5302ReportQualityController:
    """One bounded, near-boundary correction from Q45 to visually close Q44."""
    def __init__(self,max_boundary_distance=384):self.max_boundary_distance=max_boundary_distance;self.corrective_encodes=0;self.corrections_used=0
    def should_correct(self,jpeg_length):
        total=20+int(jpeg_length);reports=(total+511)//512;distance=total-(reports-1)*512
        return reports>1 and distance<=self.max_boundary_distance
    def choose(self,primary,corrected):
        self.corrective_encodes+=1
        if len(corrected)+20<=((len(primary)+20+511)//512-1)*512:self.corrections_used+=1;return corrected,44
        return primary,45

def cache_overlay(image:Image.Image,size:tuple[int,int])->CachedOverlay:
    """Precompute the sensor layer for per-frame compositing. Same arrays as the earlier numpy version (channel swap,
    3-channel alpha, premultiplied colour, 255-alpha) built with OpenCV's single-pass kernels instead of numpy
    repeat/strided copies, which made this ~3x slower than rendering the layer itself."""
    import cv2
    rgba=np.asarray(image if image.mode=="RGBA" else image.convert("RGBA"))
    if (rgba.shape[1],rgba.shape[0])!=size:rgba=cv2.resize(rgba,size,interpolation=cv2.INTER_LINEAR)
    a=rgba[:,:,3];alpha=cv2.merge((a,a,a));bgr=cv2.cvtColor(rgba,cv2.COLOR_RGBA2BGR)
    premultiplied=cv2.multiply(bgr,alpha,scale=1/255,dtype=cv2.CV_8U);inverse=cv2.bitwise_not(alpha)
    premultiplied.setflags(write=False);inverse.setflags(write=False)
    return CachedOverlay(Image.fromarray(rgba,"RGBA"),premultiplied,inverse)

ZOOM_MIN=0.1;ZOOM_MAX=8.0

def transform_active(zoom:float=1.0,pan_x:int=0,pan_y:int=0)->bool:
    """True when the user moved or scaled the media; the untouched case keeps the original, cached fast paths."""
    return abs(float(zoom)-1.0)>1e-3 or bool(int(pan_x)) or bool(int(pan_y))

def media_placement(width:int,height:int,size:tuple[int,int],mode:FitMode,zoom:float=1.0,pan_x:float=0,pan_y:float=0):
    """Where the (rotated) source lands on the LCD canvas: (left, top, drawn_width, drawn_height) in canvas pixels.
    The fit mode gives the starting size, zoom scales it around the centre and pan moves it by LCD pixels, so the
    picture can be pushed past any edge and made smaller than the screen."""
    W,H=size;w=max(1,int(width));h=max(1,int(height));mode=FitMode(mode)
    if mode==FitMode.STRETCH:sx,sy=W/w,H/h
    elif mode in (FitMode.FILL,FitMode.CROP):sx=sy=max(W/w,H/h)
    elif mode==FitMode.CENTER:sx=sy=min(1.0,W/w,H/h)
    else:sx=sy=min(W/w,H/h)
    z=max(ZOOM_MIN,min(ZOOM_MAX,float(zoom)));dw=w*sx*z;dh=h*sy*z
    return (W-dw)/2+float(pan_x),(H-dh)/2+float(pan_y),dw,dh

def _visible_box(width,height,size,placement):
    """Canvas rectangle (x0,y0,x1,y1) that shows media, and the matching source box; None when nothing is visible."""
    import math
    W,H=size;left,top,dw,dh=placement
    x0=max(0,math.floor(left));y0=max(0,math.floor(top));x1=min(W,math.ceil(left+dw));y1=min(H,math.ceil(top+dh))
    if x1-x0<1 or y1-y0<1:return None
    fx=width/dw;fy=height/dh
    source=(max(0.0,(x0-left)*fx),max(0.0,(y0-top)*fy),min(float(width),(x1-left)*fx),min(float(height),(y1-top)*fy))
    if source[2]-source[0]<=0 or source[3]-source[1]<=0:return None
    return (x0,y0,x1,y1),source

def _place_pil(im:Image.Image,size,mode,zoom,pan_x,pan_y)->Image.Image:
    out=Image.new("RGB",size,"black");box=_visible_box(im.width,im.height,size,media_placement(im.width,im.height,size,mode,zoom,pan_x,pan_y))
    if box is not None:
        (x0,y0,x1,y1),source=box;piece=im.resize((x1-x0,y1-y0),Image.Resampling.LANCZOS,box=source);out.paste(piece,(x0,y0));piece.close()
    return out

def _place_bgr(frame,out,mode,zoom,pan_x,pan_y):
    """Same placement as _place_pil for the native video path, written into the reusable LCD buffer `out`."""
    import cv2,math
    th,tw=out.shape[:2];h,w=frame.shape[:2];out.fill(0);box=_visible_box(w,h,(tw,th),media_placement(w,h,(tw,th),mode,zoom,pan_x,pan_y))
    if box is None:return out
    (x0,y0,x1,y1),(sx0,sy0,sx1,sy1)=box;ix0=int(sx0);iy0=int(sy0);ix1=max(ix0+1,min(w,math.ceil(sx1)));iy1=max(iy0+1,min(h,math.ceil(sy1)))
    crop=frame[iy0:iy1,ix0:ix1];dw=x1-x0;dh=y1-y0
    shrinking=dw<crop.shape[1] or dh<crop.shape[0]
    out[y0:y1,x0:x1]=cv2.resize(crop,(dw,dh),interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR);return out

def render_image(image:Image.Image,size:tuple[int,int],mode:FitMode=FitMode.FIT,rotation:int=0,quality:int=95,source:Path|None=None,pan_x:int=0,pan_y:int=0,zoom:float=1.0,brightness:int=100,overlay:Image.Image|None=None)->PreparedImage:
    if image.mode=="RGB" and image.info.get("oni_ready"):im=image   # decoded/rotated source from MediaPipeline's source cache: no copies
    else:
        im=ImageOps.exif_transpose(image).convert("RGB")
        if rotation%360:im=im.rotate(-rotation%360,expand=True)
    w,h=size
    if transform_active(zoom,pan_x,pan_y): out=_place_pil(im,size,mode,zoom,pan_x,pan_y)
    elif mode==FitMode.STRETCH: out=im.resize(size,Image.Resampling.LANCZOS)
    elif mode in (FitMode.FILL,FitMode.CROP): out=ImageOps.fit(im,size,Image.Resampling.LANCZOS,centering=(.5,.5))
    else:
        out=Image.new("RGB",size,"black")
        work=ImageOps.contain(im,size,Image.Resampling.LANCZOS) if mode==FitMode.FIT else im
        if mode==FitMode.CENTER and (work.width>w or work.height>h):work=ImageOps.fit(work,size,Image.Resampling.LANCZOS)
        out.paste(work,((w-work.width)//2,(h-work.height)//2))
    brightness=max(0,min(100,int(brightness)))
    if brightness!=100:
        adjusted=ImageEnhance.Brightness(out).enhance(brightness/100);out.close();out=adjusted
    if overlay is not None:
        if isinstance(overlay,CachedOverlay):overlay=overlay.image
        layer=overlay if overlay.mode=="RGBA" else overlay.convert("RGBA")
        if layer.size!=out.size:layer=layer.resize(out.size,Image.Resampling.BILINEAR)
        combined=Image.alpha_composite(out.convert("RGBA"),layer).convert("RGB");out.close();out=combined
    b=BytesIO();out.save(b,"JPEG",quality=quality,optimize=False,progressive=False,subsampling=2,dpi=(96,96))
    return PreparedImage(out,b.getvalue(),source,mode,rotation%360)

def render_static(path:Path,size:tuple[int,int],mode:FitMode=FitMode.FIT,rotation:int=0,quality:int=95,pan_x:int=0,pan_y:int=0,zoom:float=1.0,brightness:int=100)->PreparedImage:
    with Image.open(path) as src:return render_image(src,size,mode,rotation,quality,Path(path),pan_x,pan_y,zoom,brightness)

class MediaPipeline:
    """Small bounded cache for unchanged static media and protocol encoding."""
    from .capabilities import DEVICES as _DEVICE_CAPABILITIES
    TARGETS={key:value.encoded_size for key,value in _DEVICE_CAPABILITIES.items()}
    def __init__(self,max_static_entries:int=8,pid5302_report_correction:bool|None=None):
        if max_static_entries<1:raise ValueError("cache must retain at least one entry")
        import os
        self.max_static_entries=max_static_entries;self._cache=OrderedDict();self._lock=threading.Lock();self._final_buffers={};self._overlay_bases={};self._animation_frames=OrderedDict();self._animation_sizes={};self._animation_bytes=0;self._animation_bases=OrderedDict();self._animation_base_bytes=0;self.last_metrics={};self.metrics_history=deque(maxlen=2048);self.total_prepares=0;self.pid5302_quality=Pid5302ReportQualityController();self.pid5302_report_correction=(os.environ.get("ONI_LCD_PID5302_REPORT_CORRECTION","1")!="0" if pid5302_report_correction is None else bool(pid5302_report_correction));self.cache_metrics={"source_hits":0,"source_misses":0,"jpeg_skips":0,"composition_skips":0}
    def register_target(self,device_id,size):self.TARGETS[device_id]=tuple(size)
    def _target(self,device_id):
        if device_id not in self.TARGETS:
            from .devices.registry import device_definition
            self.TARGETS[device_id]=device_definition(device_id).encoded_size
        return self.TARGETS[device_id]
    @staticmethod
    def _output_rotation(device_id):
        from .devices.registry import device_definition
        orientation=device_definition(device_id).orientation
        if orientation.startswith("rotation-"):
            try:return int(orientation.removeprefix("rotation-"))%360
            except ValueError:return 0
        return 0
    def _encode(self,prepared,device_id):
        from .encoder import encode_5302,encode_5408,encode_reference,image_to_rgb565
        if device_id=="0416:5408":return encode_5408(prepared.jpeg)
        if device_id=="0416:5302":return encode_5302(prepared.jpeg)
        from .reference_runtime import reference_model
        model=reference_model(device_id)
        if device_id.startswith("community-ref:"):
            from .devices.community_panels import encode_community
            if model.pixel_format=="jpeg":return encode_community(model,jpeg=prepared.jpeg)
            if model.pixel_format=="bgr888":
                import numpy as np
                rgb=np.asarray(prepared.canvas.convert("RGB"));return encode_community(model,pixels=np.ascontiguousarray(rgb[:,:,::-1]).tobytes())
            from .devices.beadapanel_protocol import encode_rgb565
            order="RGB" if model.pixel_format=="rgb565-rgb-le" else "BGR"
            return encode_community(model,pixels=encode_rgb565(prepared.canvas,model.render_size,order=order))
        if model.pixel_format=="jpeg":return encode_reference(model,jpeg=prepared.jpeg)
        order="big" if model.pixel_format.endswith("be") else "little"
        return encode_reference(model,rgb565=image_to_rgb565(prepared.canvas,order))
    def _final_buffer(self,vid_pid):
        tw,th=self._target(vid_pid);buffer=self._final_buffers.get(vid_pid)
        if buffer is None or buffer.shape!=(th,tw,3):
            buffer=np.empty((th,tw,3),dtype=np.uint8);self._final_buffers[vid_pid]=buffer
        return buffer
    SOURCE_CACHE_PIXELS=24_000_000
    def _source(self,path:Path,stat,rotation:int)->Image.Image:
        """The decoded, EXIF-corrected, rotated photo. Moving or zooming a photo re-renders it many times per second;
        decoding the file each time made dragging stutter. One source is kept (bounded, released by release_source())."""
        key=(str(path.resolve()),stat.st_mtime_ns,stat.st_size,int(rotation)%360)
        with self._lock:
            cached=getattr(self,"_source_cache",None)
            if cached is not None and cached[0]==key:return cached[1]
        with Image.open(path) as raw:
            im=ImageOps.exif_transpose(raw).convert("RGB")
        if rotation%360:
            turned=im.rotate(-rotation%360,expand=True);im.close();im=turned
        im.info["oni_ready"]=True
        if im.width*im.height<=self.SOURCE_CACHE_PIXELS:
            with self._lock:
                old=getattr(self,"_source_cache",None);self._source_cache=(key,im)
            if old is not None and old[1] is not im:old[1].close()
        return im
    def release_source(self):
        with self._lock:old=getattr(self,"_source_cache",None);self._source_cache=None
        if old is not None:old[1].close()
    def prepare_static(self,path:Path,vid_pid:str,mode:FitMode=FitMode.FIT,rotation:int=0,quality:int=95,pan_x:int=0,pan_y:int=0,zoom:float=1.0,brightness:int=100):
        rotation=(rotation+self._output_rotation(vid_pid))%360
        path=Path(path);stat=path.stat();key=(str(path.resolve()),stat.st_mtime_ns,stat.st_size,vid_pid,mode.value,rotation,quality,int(pan_x),int(pan_y),round(float(zoom),3),int(brightness))
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key);self.cache_metrics["source_hits"]+=1;self.cache_metrics["composition_skips"]+=1;self.cache_metrics["jpeg_skips"]+=1;return self._cache[key]
            self.cache_metrics["source_misses"]+=1
        prepared=render_image(self._source(path,stat,rotation),self._target(vid_pid),mode,rotation,quality,path,pan_x,pan_y,zoom,brightness)
        encoded=self._encode(prepared,vid_pid)
        preview=prepared.canvas.copy();preview.thumbnail((720,240));prepared.canvas.close()
        value=(PreparedImage(preview,b"",prepared.source,prepared.mode,prepared.rotation),encoded)
        with self._lock:
            self._cache[key]=value;self._cache.move_to_end(key)
            while len(self._cache)>self.max_static_entries:
                _,old=self._cache.popitem(last=False);old[0].canvas.close()
        return value
    def prepare_static_overlay(self,path:Path,vid_pid:str,mode:FitMode,rotation:int,quality:int,pan_x:int,pan_y:int,zoom:float,brightness:int,overlay):
        """Photo + live sensor overlay. The photo is decoded, transformed and fitted once (cached by file identity and
        transform); each sensor update only composites the overlay and encodes. Pixels are identical to
        prepare_image(Image.open(path), ..., overlay), which re-decoded and re-fitted the photo on every update."""
        rotation=(rotation+self._output_rotation(vid_pid))%360
        path=Path(path);stat=path.stat();key=("overlay-base",str(path.resolve()),stat.st_mtime_ns,stat.st_size,vid_pid,mode.value,rotation,int(pan_x),int(pan_y),round(float(zoom),3),int(brightness))
        with self._lock:base=self._overlay_bases.get(key)
        if base is None:
            fitted=render_image(self._source(path,stat,rotation),self._target(vid_pid),mode,rotation,95,path,pan_x,pan_y,zoom,brightness)
            base=fitted.canvas.convert("RGBA");fitted.canvas.close()
            with self._lock:
                self._overlay_bases[key]=base
                while len(self._overlay_bases)>2:self._overlay_bases.pop(next(iter(self._overlay_bases))).close()
            self.cache_metrics["overlay_base_misses"]=self.cache_metrics.get("overlay_base_misses",0)+1
        else:self.cache_metrics["overlay_base_hits"]=self.cache_metrics.get("overlay_base_hits",0)+1
        layer=overlay.image if isinstance(overlay,CachedOverlay) else overlay
        if layer.mode!="RGBA":layer=layer.convert("RGBA")
        if layer.size!=base.size:layer=layer.resize(base.size,Image.Resampling.BILINEAR)
        out=Image.alpha_composite(base,layer).convert("RGB")
        b=BytesIO();out.save(b,"JPEG",quality=quality,optimize=False,progressive=False,subsampling=2,dpi=(96,96))
        prepared=PreparedImage(out,b.getvalue(),path,mode,rotation);encoded=self._encode(prepared,vid_pid);self.total_prepares+=1
        return prepared,encoded
    def prepare_animation_frame(self,source_key:tuple,frame_index:int,image:Image.Image,vid_pid:str,mode:FitMode=FitMode.FIT,rotation:int=0,quality:int=95,pan_x:int=0,pan_y:int=0,zoom:float=1.0,brightness:int=100):
        """GIF / animated WebP frames repeat every loop: fit + JPEG + protocol framing are done once per distinct frame and
        transform, then reused (bounded LRU by bytes). Output bytes are exactly those prepare_image() produces."""
        key=(source_key,int(frame_index),vid_pid,mode.value,int(rotation),int(quality),int(pan_x),int(pan_y),round(float(zoom),3),int(brightness))
        with self._lock:
            hit=self._animation_frames.get(key)
            if hit is not None:
                self._animation_frames.move_to_end(key);self.cache_metrics["animation_hits"]=self.cache_metrics.get("animation_hits",0)+1
                preview,encoded=hit;return PreparedImage(preview.copy(),b"",None,mode,rotation),encoded
        prepared,encoded=self.prepare_image(image,vid_pid,mode,rotation,quality,pan_x,pan_y,zoom,brightness)
        preview=prepared.canvas.copy();preview.thumbnail((720,240))
        size=encoded.total_bytes+preview.width*preview.height*3
        with self._lock:
            self.cache_metrics["animation_misses"]=self.cache_metrics.get("animation_misses",0)+1
            self._animation_frames[key]=(preview,encoded);self._animation_bytes+=size;self._animation_sizes[key]=size
            while self._animation_bytes>48*1024*1024 or len(self._animation_frames)>512:
                old_key,(old_preview,_)=self._animation_frames.popitem(last=False);old_preview.close();self._animation_bytes-=self._animation_sizes.pop(old_key)
        return prepared,encoded
    ANIMATION_BASE_BUDGET=80*1024*1024
    def prepare_animation_overlay(self,source_key:tuple,frame_index:int,frame_count:int,image:Image.Image,vid_pid:str,mode:FitMode,rotation:int,quality:int,pan_x:int,pan_y:int,zoom:float,brightness:int,overlay):
        """GIF / animated WebP + live sensor overlay. The fitted frame (the LANCZOS resize is most of the cost) repeats every
        loop, so it is kept per frame index and only the overlay composite + JPEG run per frame. Bytes are identical to
        prepare_image(image, ..., overlay). Used only when every frame of the animation fits the memory budget; otherwise
        an LRU smaller than the loop would miss on every frame, so the uncached path is taken."""
        target=self._target(vid_pid);frame_bytes=target[0]*target[1]*3
        if frame_count<=1 or frame_count*frame_bytes>self.ANIMATION_BASE_BUDGET:
            self.cache_metrics["animation_overlay_uncached"]=self.cache_metrics.get("animation_overlay_uncached",0)+1
            return self.prepare_image(image,vid_pid,mode,rotation,quality,pan_x,pan_y,zoom,brightness,overlay)
        rotation=(rotation+self._output_rotation(vid_pid))%360
        key=("anim-base",source_key,int(frame_index),vid_pid,mode.value,rotation,int(pan_x),int(pan_y),round(float(zoom),3),int(brightness))
        with self._lock:base=self._animation_bases.get(key)
        if base is None:
            fitted=render_image(image,target,mode,rotation,95,None,pan_x,pan_y,zoom,brightness);base=fitted.canvas   # RGB: 3/4 of the memory of RGBA
            with self._lock:
                self._animation_bases[key]=base;self._animation_base_bytes+=frame_bytes
                while self._animation_base_bytes>self.ANIMATION_BASE_BUDGET:
                    self._animation_bases.popitem(last=False)[1].close();self._animation_base_bytes-=frame_bytes
            self.cache_metrics["animation_base_misses"]=self.cache_metrics.get("animation_base_misses",0)+1
        else:
            with self._lock:self._animation_bases.move_to_end(key)
            self.cache_metrics["animation_base_hits"]=self.cache_metrics.get("animation_base_hits",0)+1
        layer=overlay.image if isinstance(overlay,CachedOverlay) else overlay
        if layer.mode!="RGBA":layer=layer.convert("RGBA")
        if layer.size!=base.size:layer=layer.resize(base.size,Image.Resampling.BILINEAR)
        rgba=base.convert("RGBA");out=Image.alpha_composite(rgba,layer).convert("RGB");rgba.close()
        b=BytesIO();out.save(b,"JPEG",quality=quality,optimize=False,progressive=False,subsampling=2,dpi=(96,96))
        prepared=PreparedImage(out,b.getvalue(),None,mode,rotation);encoded=self._encode(prepared,vid_pid);self.total_prepares+=1
        return prepared,encoded
    def drop_animation_bases(self):
        """Release the per-frame GIF bases (up to ANIMATION_BASE_BUDGET) as soon as that animation stops playing."""
        with self._lock:
            for base in self._animation_bases.values():base.close()
            self._animation_bases.clear();self._animation_base_bytes=0
    def prepare_image(self,image:Image.Image,vid_pid:str,mode:FitMode=FitMode.FIT,rotation:int=0,quality:int=95,pan_x:int=0,pan_y:int=0,zoom:float=1.0,brightness:int=100,overlay:Image.Image|None=None):
        """Prepare one decoded animation/video frame without retaining it."""
        rotation=(rotation+self._output_rotation(vid_pid))%360
        prepared=render_image(image,self._target(vid_pid),mode,rotation,quality,None,pan_x,pan_y,zoom,brightness,overlay)
        encoded=self._encode(prepared,vid_pid)
        self.total_prepares+=1
        return prepared,encoded
    def prepare_bgr(self,bgr,vid_pid:str,mode:FitMode=FitMode.FIT,rotation:int=0,quality:int=88,
                    pan_x:int=0,pan_y:int=0,zoom:float=1.0,generate_preview:bool=True,brightness:int=100,overlay_rgba=None):
        """Fast native video path: early scale, turbo-JPEG, one small preview."""
        import cv2
        if not _opencv_configured:configure_opencv_threads()
        from .encoder import encode_5302,encode_5408,encode_reference,image_to_rgb565
        rotation=(rotation+self._output_rotation(vid_pid))%360
        total_started=time.perf_counter();frame=bgr
        turns=(rotation%360)//90
        if turns==1:frame=cv2.rotate(frame,cv2.ROTATE_90_CLOCKWISE)
        elif turns==2:frame=cv2.rotate(frame,cv2.ROTATE_180)
        elif turns==3:frame=cv2.rotate(frame,cv2.ROTATE_90_COUNTERCLOCKWISE)
        tw,th=self._target(vid_pid);h,w=frame.shape[:2];free=transform_active(zoom,pan_x,pan_y)
        if free:out=_place_bgr(frame,self._final_buffer(vid_pid),mode,zoom,pan_x,pan_y)
        elif mode==FitMode.STRETCH:out=cv2.resize(frame,(tw,th),interpolation=cv2.INTER_AREA)
        elif mode in (FitMode.FILL,FitMode.CROP):
            scale=max(tw/w,th/h);nw,nh=max(1,round(w*scale)),max(1,round(h*scale));work=frame if (nw,nh)==(w,h) else cv2.resize(frame,(nw,nh),interpolation=cv2.INTER_AREA);x=(nw-tw)//2;y=(nh-th)//2;out=work[y:y+th,x:x+tw]
        else:
            scale=min(1.0 if mode==FitMode.CENTER else float("inf"),tw/w,th/h);nw,nh=max(1,round(w*scale)),max(1,round(h*scale));work=frame if (nw,nh)==(w,h) else cv2.resize(frame,(nw,nh),interpolation=cv2.INTER_AREA)
            # Fit/Center previously allocated and zeroed a new full LCD canvas
            # for every frame. Each MediaPipeline has one consumer, so this
            # device-sized buffer is safe to reuse after synchronous JPEG and
            # preview creation complete.
            out=self._final_buffer(vid_pid);out.fill(0);left=(tw-nw)//2;top=(th-nh)//2;out[top:top+nh,left:left+nw]=work
        brightness=max(0,min(100,int(brightness)))
        if brightness!=100:out=cv2.multiply(out,brightness/100)
        if overlay_rgba is not None:
            if isinstance(overlay_rgba,CachedOverlay):
                # `out` is owned by this pipeline for Fit/Center and may be
                # blended in place, eliminating two full-frame temporaries.
                if free or mode in (FitMode.FIT,FitMode.CENTER):
                    cv2.multiply(out,overlay_rgba.inverse_alpha,dst=out,scale=1/255,dtype=cv2.CV_8U);cv2.add(out,overlay_rgba.premultiplied_bgr,dst=out)
                else:out=cv2.add(cv2.multiply(out,overlay_rgba.inverse_alpha,scale=1/255,dtype=cv2.CV_8U),overlay_rgba.premultiplied_bgr)
            else:
                layer=overlay_rgba
                if isinstance(layer,Image.Image):layer=np.asarray(layer.convert("RGBA"))
                if layer.shape[1]!=tw or layer.shape[0]!=th:layer=cv2.resize(layer,(tw,th),interpolation=cv2.INTER_LINEAR)
                alpha=np.repeat(layer[:,:,3:4],3,axis=2);overlay_bgr=np.ascontiguousarray(layer[:,:,:3][:,:,::-1])
                out=cv2.add(cv2.multiply(out,255-alpha,scale=1/255,dtype=cv2.CV_8U),cv2.multiply(overlay_bgr,alpha,scale=1/255,dtype=cv2.CV_8U))
        transform_ms=(time.perf_counter()-total_started)*1000
        def encode_options(selected_quality):
            result=[cv2.IMWRITE_JPEG_QUALITY,int(selected_quality),cv2.IMWRITE_JPEG_PROGRESSIVE,0,cv2.IMWRITE_JPEG_OPTIMIZE,0]
            if hasattr(cv2,"IMWRITE_JPEG_SAMPLING_FACTOR"):result += [cv2.IMWRITE_JPEG_SAMPLING_FACTOR,cv2.IMWRITE_JPEG_SAMPLING_FACTOR_420]
            return result
        encode_started=time.perf_counter();ok,jpeg=cv2.imencode(".jpg",out,encode_options(quality));chosen_quality=int(quality);corrective=0
        if not ok:raise ValueError("OpenCV JPEG encoding failed")
        jpeg_bytes=None
        if vid_pid=="0416:5302" and int(quality)==45 and self.pid5302_report_correction and self.pid5302_quality.should_correct(len(jpeg)):
            ok2,jpeg2=cv2.imencode(".jpg",out,encode_options(44));corrective=1
            if not ok2:raise ValueError("OpenCV corrective JPEG encoding failed")
            primary_bytes=jpeg.tobytes();corrected_bytes=jpeg2.tobytes();jpeg_bytes,chosen_quality=self.pid5302_quality.choose(primary_bytes,corrected_bytes)
        encode_ms=(time.perf_counter()-encode_started)*1000
        if jpeg_bytes is None:jpeg_bytes=jpeg.tobytes()
        framing_started=time.perf_counter()
        if vid_pid=="0416:5408":encoded=encode_5408(jpeg_bytes)
        elif vid_pid=="0416:5302":encoded=encode_5302(jpeg_bytes)
        else:
            from .reference_runtime import reference_model
            model=reference_model(vid_pid)
            if vid_pid.startswith("community-ref:"):
                from .devices.community_panels import encode_community
                if model.pixel_format=="jpeg":encoded=encode_community(model,jpeg=jpeg_bytes)
                elif model.pixel_format=="bgr888":encoded=encode_community(model,pixels=np.ascontiguousarray(out).tobytes())
                else:
                    from .devices.beadapanel_protocol import encode_rgb565
                    pil=Image.fromarray(cv2.cvtColor(out,cv2.COLOR_BGR2RGB));order="RGB" if model.pixel_format=="rgb565-rgb-le" else "BGR";encoded=encode_community(model,pixels=encode_rgb565(pil,model.render_size,order=order));pil.close()
            elif model.pixel_format=="jpeg":encoded=encode_reference(model,jpeg=jpeg_bytes)
            else:
                pil=Image.fromarray(cv2.cvtColor(out,cv2.COLOR_BGR2RGB));encoded=encode_reference(model,rgb565=image_to_rgb565(pil,"big" if model.pixel_format.endswith("be") else "little"));pil.close()
        framing_ms=(time.perf_counter()-framing_started)*1000
        canvas=None
        if generate_preview:
            scale=min(720/tw,240/th,1);preview=cv2.resize(out,(max(1,int(tw*scale)),max(1,int(th*scale))),interpolation=cv2.INTER_AREA)
            canvas=Image.fromarray(cv2.cvtColor(preview,cv2.COLOR_BGR2RGB))
        self.last_metrics={"timestamp":time.perf_counter(),"transform_ms":transform_ms,"jpeg_encode_ms":encode_ms,"framing_ms":framing_ms,"total_prepare_ms":(time.perf_counter()-total_started)*1000,"jpeg_bytes":len(jpeg_bytes),"protocol_bytes":encoded.total_bytes,"quality":chosen_quality,"corrective_encode":corrective,"reused_final_buffer":free or mode in (FitMode.FIT,FitMode.CENTER),"avoided_full_frame_temporaries":3 if overlay_rgba is not None and isinstance(overlay_rgba,CachedOverlay) and mode in (FitMode.FIT,FitMode.CENTER) else 1 if mode in (FitMode.FIT,FitMode.CENTER) else 0};self.metrics_history.append(self.last_metrics.copy());self.total_prepares+=1;return PreparedImage(canvas,b"",None,mode,rotation%360),encoded
    @property
    def cache_entries(self):
        with self._lock:return len(self._cache)
    def clear(self):
        self.release_source()
        with self._lock:
            for prepared,_ in self._cache.values():prepared.canvas.close()
            self._cache.clear();self._final_buffers.clear()
            for base in self._overlay_bases.values():base.close()
            self._overlay_bases.clear()
            for preview,_ in self._animation_frames.values():preview.close()
            self._animation_frames.clear();self._animation_sizes.clear();self._animation_bytes=0
            for base in self._animation_bases.values():base.close()
            self._animation_bases.clear();self._animation_base_bytes=0
