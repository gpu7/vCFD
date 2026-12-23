# pvbatch: inhaler geometry/mesh. Idealized, illustrative geometry — not a specific commercial device.
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "inhaler_geometry.png"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 800]
display = Show(reader, view)
display.Representation = "Surface With Edges"
view.ResetCamera()
view.CameraPosition = [0.04, -0.04, 0.03]
view.CameraFocalPoint = [0.0, 0.0, 0.014]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 800])
