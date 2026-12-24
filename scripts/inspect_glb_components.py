"""Print connected surface components, welding identical positions for analysis."""
import bpy
from collections import defaultdict
import numpy as np

o=bpy.data.objects["SM_Fish"]
v=np.array([p.co[:] for p in o.data.vertices])
parent=list(range(len(v)))
def root(i):
    while parent[i]!=i:
        parent[i]=parent[parent[i]]
        i=parent[i]
    return i
def join(a,b):
    a,b=root(a),root(b)
    if a!=b: parent[b]=a
seen={}
for i,p in enumerate(v):
    key=tuple(np.round(p,6))
    if key in seen: join(i,seen[key])
    else: seen[key]=i
for e in o.data.edges: join(*e.vertices)
groups=defaultdict(list)
for i in range(len(v)): groups[root(i)].append(i)
for ids in sorted(groups.values(),key=len,reverse=True)[:30]:
    p=v[ids]
    print("COMP",len(ids),"min",np.round(p.min(0),3),"max",np.round(p.max(0),3))
print("TOTAL",len(groups))
