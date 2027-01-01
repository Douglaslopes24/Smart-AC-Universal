"""O chão de uma câmera como uma reta: a altura que uma pessoa tem na imagem conforme onde estão os pés dela.

Quem aprende a reta é ``Ground``, no serviço ``vision``. Aqui ficam só as contas, para quem recebe a reta pronta.
"""

from dataclasses import dataclass

# Altura média de quem passa, em metros.
PERSON = 1.7
# Alcance da lente, em alturas da imagem. As lentes comuns de segurança (2,8 a 4 mm) ficam entre 0,8 e 1,3. Com uma
# lente mais fechada, quem anda em direção à câmera parece um pouco mais lento do que é.
_LENS = 1.0
# Menor inclinação da reta em que dá para medir a altura de alguém acima do chão. É a de uma câmera a 8 metros.
_FLATTEST = 0.2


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

    def below(self, top: float, size: float = 1.0) -> float | None:
        """Onde pisa quem tem a cabeça em ``top`` e ``size`` vezes a altura comum."""
        slope = self.slope * size
        if not self.ready or slope > 0.85:
            return None
        return (top - slope * self.horizon) / (1 - slope)

    def foot_of(self, top: float, height: float) -> float:
        """Onde estão os pés. Cortados pela borda de baixo, são calculados pela posição da cabeça."""
        foot = top + height
        return foot if foot < 0.99 else max(foot, self.below(top) or foot)

    def above(self, foot: float, height: float, size: float = 1.0) -> float | None:
        """A quantos metros do chão estão os pés de alguém com ``size`` vezes a altura comum.

        Quem sobe em um muro continua com o mesmo tamanho na imagem. Andando para longe, diminuiria. Vazio para uma
        câmera muito alta, em que alguns por cento de erro na caixa já seriam metros.
        """
        if self.slope < _FLATTEST or height < self.smallest / 2:
            return None
        below = self.horizon + height / (self.slope * size)
        return (below - foot) * PERSON * size / height

    def place(self, center: float, foot: float) -> tuple[float, float] | None:
        """Posição no chão, vista de cima: metros para o lado e de distância. ``center`` em alturas da imagem."""
        height = self.expected(foot)
        if height is None:
            return None
        return center * PERSON / height, _LENS * PERSON / height
