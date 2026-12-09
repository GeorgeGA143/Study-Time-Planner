from PyQt6.QtWidgets import QFrame, QLayout


class Frame(QFrame):
    def __init__(
        self,
        layout: QLayout | None = None,
        name: str | None = None,
        shape: str | None = None,
        width: tuple[int, int] | tuple[int] | None = None,
        shadow: str | None = None,
    ) -> None:
        super().__init__()

        if name is not None:
            self.setObjectName(name)

        if shape is not None:
            if not hasattr(self.Shape, shape):
                raise ValueError(f"Unknown frame shape: {shape!r}")
            self.setFrameShape(getattr(self.Shape, shape))
        if shadow is not None:
            if not hasattr(self.Shadow, shadow):
                raise ValueError(f"Unknown frame shadow: {shadow!r}")
            self.setFrameShadow(getattr(self.Shadow, shadow))
        if width is not None:
            self.setLineWidth(width[0])
            if len(width) == 2:
                self.setMidLineWidth(width[1])

        if layout is not None:
            self.setLayout(layout)