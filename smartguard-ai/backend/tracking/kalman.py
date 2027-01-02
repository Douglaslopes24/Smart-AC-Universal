"""Estimativa de posição e velocidade de uma caixa entre uma imagem e outra.

Centro, largura e altura são tratados separadamente. Assim o filtro de Kalman vira contas simples, sem matrizes,
e aceita qualquer intervalo entre as imagens: a análise não tem cadência fixa.
"""

import math

Box = tuple[float, float, float, float]

# Em alturas do próprio objeto: quanto a posição medida oscila e quanto a velocidade pode mudar por segundo.
_MEASURE = (0.05, 0.05, 0.06, 0.06)
_AGILITY = (1.2, 1.2, 0.3, 0.3)
_START_SPEED = (2.0, 2.0, 0.4, 0.4)
# Sem ser visto, o objeto não segue em linha reta para sempre: a velocidade estimada vai a zero neste ritmo.
_FADE_SECONDS = 1.5


class BoxFilter:
    __slots__ = ("value", "var", "velocity")

    def __init__(self, box: Box) -> None:
        self.value = list(_to_center(box))
        self.velocity = [0.0] * 4
        height = box[3]
        # Por eixo: incerteza da posição, da ligação entre as duas e da velocidade.
        self.var = [
            [(measure * height) ** 2, 0.0, (speed * height) ** 2]
            for measure, speed in zip(_MEASURE, _START_SPEED, strict=True)
        ]

    @property
    def box(self) -> Box:
        x, y, width, height = self.value
        width, height = max(width, 1.0), max(height, 1.0)
        return x - width / 2, y - height / 2, width, height

    def advance(self, seconds: float) -> None:
        if seconds <= 0:
            return
        keep = math.exp(-seconds / _FADE_SECONDS)
        reach = _FADE_SECONDS * (1 - keep)
        height = max(self.value[3], 1.0)
        for axis, agility in enumerate(_AGILITY):
            self.value[axis] += self.velocity[axis] * reach
            self.velocity[axis] *= keep
            position, link, speed = self.var[axis]
            noise = (agility * height) ** 2
            self.var[axis] = [
                position + 2 * reach * link + reach * reach * speed + noise * seconds**3 / 3,
                keep * (link + reach * speed) + noise * seconds**2 / 2,
                keep * keep * speed + noise * seconds,
            ]

    def correct(self, box: Box) -> None:
        for axis, (measured, measure) in enumerate(zip(_to_center(box), _MEASURE, strict=True)):
            position, link, speed = self.var[axis]
            total = position + (measure * box[3]) ** 2
            gain, gain_speed = position / total, link / total
            error = measured - self.value[axis]
            self.value[axis] += gain * error
            self.velocity[axis] += gain_speed * error
            self.var[axis] = [(1 - gain) * position, (1 - gain) * link, speed - gain_speed * link]

    def doubt(self) -> float:
        """Desvio esperado da posição prevista, em alturas do objeto."""
        return math.sqrt(max(self.var[0][0], self.var[1][0])) / max(self.value[3], 1.0)


def _to_center(box: Box) -> Box:
    x, y, width, height = box
    return x + width / 2, y + height / 2, width, height
