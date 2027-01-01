"""Compara as cores da roupa de duas pessoas.

As cores chegam prontas de quem vê as imagens (``look``), em texto. Aqui só há contas simples, porque o serviço que
compara não tem bibliotecas de imagem. Roupa parecida não quer dizer mesma pessoa. A comparação desfaz dúvidas de
lugar e conta passagens; nunca diz quem é alguém, e nada disto vai para o banco de dados.
"""

import math
from operator import mul

# Para cada parte do corpo, tronco e pernas: quanto há de cada cor e de cada tom entre o preto e o branco.
PARTS, HUES, GREYS = 2, 8, 6

# Semelhanças medidas com vídeo real de câmeras de segurança.
# Reapareceu onde sumiu, segundos depois: basta não ser claramente outra pessoa.
COMPATIBLE = 0.8
# Voltou minutos depois: só com roupa quase igual. Oito de cada dez voltas da mesma pessoa passam daqui.
SAME = 0.93
# Parte das pessoas diferentes que, mesmo assim, passam de ``SAME`` umas com as outras.
CHANCE = 0.06


def alike(a: str, b: str) -> float:
    """De 0 a 1."""
    first, second = bytes.fromhex(a), bytes.fromhex(b)
    scale = math.sqrt(sum(map(mul, first, first)) * sum(map(mul, second, second)))
    return sum(map(mul, first, second)) / scale if scale else 0.0


def plain(look: str) -> float:
    """Quanto a roupa é lisa e sem cor, de 0 a 1. Preto, cinza e branco são o que mais gente veste."""
    values = bytes.fromhex(look)
    size = HUES + GREYS
    tops = [max(values[part * size + HUES : (part + 1) * size]) for part in range(PARTS)]
    return sum((top / 255) ** 2 for top in tops) / PARTS


def by_chance(expected: float, found: int) -> float:
    """Probabilidade de achar ``found`` ou mais parecidos quando o acaso daria ``expected`` em média."""
    return max(0.0, 1 - math.exp(-expected) * sum(expected**n / math.factorial(n) for n in range(found)))
