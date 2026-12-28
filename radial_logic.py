"""Pure radial geometry and keyboard selection for MirrorPanel's original wheel."""
import math

def sector_at(x,y,r_inner=62,r_outer=155,count=6):
    r=math.hypot(x,y)
    if not r_inner<=r<=r_outer:return None
    # Screen y grows downward: top is sector 0, clockwise is increasing.
    degrees=(math.degrees(math.atan2(x,-y))+360)%360
    step=360/count
    return int((degrees+step/2)//step)%count

def cycle_sector(current,delta,count=6):
    return (current+delta)%count if current is not None else (0 if delta>=0 else count-1)
