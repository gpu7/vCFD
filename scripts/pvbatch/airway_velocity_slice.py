# pvbatch: velocity magnitude on the y=0 symmetry slice.
# Idealized, illustrative geometry — not patient-specific clinical data.
from paraview.simple import *
import sys

case_foam = sys.argv[1] if len(sys.argv) > 1 else "case.foam"
out_png = sys.argv[2] if len(sys.argv) > 2 else "airway_velocity_slice.png"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U", "p"]
UpdatePipeline()
slice_filter = Slice(Input=reader)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [0.0, 0.0, 0.08]
slice_filter.SliceType.Normal = [0.0, 1.0, 0.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 800]
display = Show(slice_filter, view)
ColorBy(display, ("CELLS", "U", "Magnitude"))
display.SetScalarBarVisibility(view, True)
lut = GetColorTransferFunction("U")
lut.RescaleTransferFunction(0.0, 1.0)
view.ResetCamera()
view.CameraPosition = [0.0, -0.18, 0.08]
view.CameraFocalPoint = [0.0, 0.0, 0.08]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 800])
