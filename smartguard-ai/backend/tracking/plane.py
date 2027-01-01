"""O chão de uma câmera como uma reta: a altura que uma pessoa tem na imagem conforme onde estão os pés dela.

Quem aprende a reta é ``Ground``, no serviço ``vision``. Aqui ficam só as contas, para quem recebe a reta pronta.
"""

from dataclasses import dataclass

# Altura média de quem passa, em metros.
PERSON = 1.7
# Alcance da lente, em alturas da imagem. As lentes comuns de segurança (2,8 a 4 mm) ficam entre 0,8 e 1,3. Com uma
# lente mais fechada, quem anda em direção à câmera parece um pouco mais lento do que é.
_LENS = 1.0


@dataclass(frozen=True, slots=True)
class Plane:
    """Altura de uma pessoa = ``slope`` vezes a distância dos pés até o horizonte, em alturas da imagem."""

    slope: float = 0.0
    horizon: float = 0.0
    # Menor altura medida. Abaixo da metade dela, não há medida que preste.
    smallest: float = 1.0

    @property
    def ready(self) -> bool:
        return self.slope > 0

    def dump(self) -> list[float] | None:
        """Como segue nas mensagens. Vazio enquanto não há medida."""
        return [round(value, 4) for value in (self.slope, self.horizon, self.smallest)] if self.ready else None

    def expected(self, foot: float) -> float | None:
        """Altura que uma pessoa teria com os pés neste ponto. Vazio perto do horizonte, onde não há medida."""
        height = self.slope * (foot - self.horizon)
        return height if self.ready and height > 0.5 * self.smallest else None

    def foot_of(self, top: float, height: float) -> float:
        """Onde estão os pés. Cortados pela borda de baixo, são calculados pela posição da cabeça."""
        foot = top + height
        if foot < 0.99 or not self.ready or self.slope > 0.85:
            return foot
        return max(foot, (top - self.slope * self.horizon) / (1 - self.slope))

    def place(self, center: float, foot: float) -> tuple[float, float] | None:
        """Posição no chão, vista de cima: metros para o lado e de distância. ``center`` em alturas da imagem."""
        height = self.expected(foot)
        if height is None:
            return None
        return center * PERSON / height, _LENS * PERSON / height
