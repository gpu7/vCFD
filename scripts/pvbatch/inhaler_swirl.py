# pvbatch: inhaler chamber vorticity.
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "inhaler_swirl.png"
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
slice_filter.SliceType.Origin = [0.0, 0.0, 0.005]
slice_filter.SliceType.Normal = [0.0, 0.0, 1.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [900, 900]
display = Show(slice_filter, view)
ColorBy(display, ("POINTS", "Vorticity", "Magnitude"))
display.SetScalarBarVisibility(view, True)
view.ResetCamera()
Render()
SaveScreenshot(out_png, view, ImageResolution=[900, 900])
