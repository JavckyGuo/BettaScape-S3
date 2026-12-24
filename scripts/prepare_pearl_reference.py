"""Prepare the supplied pale betta reference for a separate body and fin model."""
import argparse
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

# Coordinates in the supplied square reference, in thousandths.
OUTLINE = [(15,470),(44,437),(84,409),(87,375),(94,346),(106,314),
 (109,291),(139,269),(167,248),(204,226),(222,192),(240,148),
 (253,143),(264,155),(281,128),(305,130),(331,127),(351,123),
 (388,102),(407,82),(423,65),(441,74),(473,84),(511,99),
 (529,79),(548,102),(580,133),(611,168),(638,207),(651,252),
 (661,284),(687,290),(730,284),(778,285),(822,294),(864,306),
 (904,322),(942,335),(961,341),(977,353),(980,368),(969,383),
 (945,400),(915,421),(878,441),(844,458),(853,480),(873,526),
 (890,574),(908,635),(912,683),(905,722),(894,754),(882,748),
 (872,729),(861,773),(841,816),(819,842),(811,887),(794,909),
 (778,899),(755,919),(726,923),(704,913),(687,891),(672,909),
 (649,910),(631,892),(607,906),(580,901),(551,907),(524,907),
 (500,915),(480,904),(459,899),(435,891),(421,866),(406,887),
 (382,889),(356,887),(329,869),(303,842),(280,826),(258,819),
 (237,829),(212,831),(185,823),(163,807),(142,788),(135,756),
 (140,719),(136,690),(127,664),(119,638),(111,625),(91,614),
 (91,598),(99,589),(69,583),(46,567),(34,546),(34,519),
 (40,500),(64,490),(86,480),(96,468),(75,472),(53,481),(32,480)]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--image",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    im=np.array(Image.open(a.image).convert("RGB").resize((1400,1400),Image.Resampling.LANCZOS))
    n=im.shape[0]
    poly=np.round(np.array(OUTLINE)*n/1000).astype(np.int32)
    region=np.zeros((n,n),np.uint8)
    cv2.fillPoly(region,[poly],255)
    # Let the dark-background boundary determine the fin edge. The traced
    # polygon is a loose exclusion region, especially around the upper fins.
    outside=cv2.distanceTransform((region==0).astype(np.uint8),cv2.DIST_L2,5)
    allowance=np.full((n,1),24.0,np.float32)
    allowance[int(n*.82):]=4.0
    region=np.where(outside<=allowance,255,0).astype(np.uint8)
    # Reference has a dark background. Keep the strongest connected foreground
    # within the traced outline and exclude the bright gravel below it.
    brightness=im.max(axis=2)
    binary=((brightness>57)&(region>0)).astype(np.uint8)
    binary=cv2.morphologyEx(binary,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7)))
    count,labels,stats,_=cv2.connectedComponentsWithStats(binary,8)
    label=1+np.argmax(stats[1:,cv2.CC_STAT_AREA])
    mask=(labels==label).astype(np.uint8)*255
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(mask,[max(contours,key=cv2.contourArea)],-1,255,cv2.FILLED)
    mask=cv2.GaussianBlur(mask,(5,5),.9)
    rgba=np.dstack((im,mask))
    Image.fromarray(rgba).save(a.out/"reference.png")
    # Remove the photographed eye from the body projection. Separate domed
    # eyes below provide a stable appearance as the fish turns toward camera.
    eye=np.zeros_like(mask)
    cv2.ellipse(eye,(round(.918*n),round(.354*n)),(round(.020*n),round(.020*n)),0,0,360,255,-1)
    body_rgb=cv2.inpaint(im,eye,9,cv2.INPAINT_TELEA)
    # Extend edge colors beyond the cutout so the loft's upper and lower
    # surfaces never sample the dark aquarium background.
    from scipy.ndimage import distance_transform_edt
    valid=mask>180
    nearest=distance_transform_edt(~valid,return_distances=False,return_indices=True)
    body_rgb[~valid]=body_rgb[tuple(nearest[:,~valid])]
    Image.fromarray(body_rgb).save(a.out/"body.png")
    # Loft stations in image coordinates, x, upper edge, lower edge.
    stations=np.array([[.49,.421,.450],[.53,.397,.468],[.59,.361,.482],
      [.65,.320,.491],[.71,.298,.493],[.77,.290,.482],[.83,.299,.459],
      [.88,.315,.435],[.92,.328,.414],[.95,.341,.392],[.969,.350,.380],
      [.977,.361,.369]])
    import json
    (a.out/"stations.json").write_text(json.dumps(stations.tolist()),"utf-8")
    body=np.zeros_like(mask)
    xs=np.linspace(stations[0,0],stations[-1,0],500)
    top=np.interp(xs,stations[:,0],stations[:,1])
    bottom=np.interp(xs,stations[:,0],stations[:,2])
    contour=np.round(np.column_stack((np.r_[xs,xs[::-1]],np.r_[top,bottom[::-1]]))*n).astype(np.int32)
    cv2.fillPoly(body,[contour],255)
    body=cv2.erode(body,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(11,11)))
    fin=mask.astype(np.float32)*(1-body.astype(np.float32)/255)
    Image.fromarray(np.dstack((im,fin.astype(np.uint8)))).save(a.out/"fins.png")
    print("Foreground pixels",int((mask>128).sum()))

if __name__=="__main__":
    main()
