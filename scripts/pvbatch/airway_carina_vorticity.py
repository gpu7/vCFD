# pvbatch: vorticity magnitude near the carina.
# Idealized, illustrative geometry — not patient-specific clinical data.
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "airway_carina_vorticity.png"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U"]
UpdatePipeline()
grad = Gradient(Input=reader)
grad.ScalarArray = ["POINTS", "U"]
grad.ComputeVorticity = 1
UpdatePipeline()
slice_filter = Slice(Input=grad)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [0.0, 0.0, 0.100]
slice_filter.SliceType.Normal = [0.0, 1.0, 0.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1000, 800]
display = Show(slice_filter, view)
ColorBy(display, ("POINTS", "Vorticity", "Magnitude"))
display.SetScalarBarVisibility(view, True)
view.ResetCamera()
view.CameraPosition = [0.0, -0.08, 0.105]
view.CameraFocalPoint = [0.0, 0.0, 0.105]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1000, 800])
