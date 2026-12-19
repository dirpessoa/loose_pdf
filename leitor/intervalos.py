"""Leitura de intervalos de páginas escritos pelo usuário, como "1-3, 5, 8-"."""

from __future__ import annotations
from leitor.idioma import tr  # noqa: E402


class IntervaloInvalido(ValueError):
    """Mensagem pronta para mostrar ao usuário."""


def ler_intervalos(texto: str, total: int) -> list[list[int]]:
    """Converte "1-3, 5, 8-" em grupos de páginas (contando do zero).

    Aceita:
      "4"     só a página 4
      "1-3"   da 1 à 3
      "8-"    da 8 até o fim
      "-2"    do início até a 2
    Separadores: vírgula ou ponto e vírgula.
    """
    grupos: list[list[int]] = []
    pedacos = [p.strip() for p in texto.replace(";", ",").split(",")]
    pedacos = [p for p in pedacos if p]
    if not pedacos:
        raise IntervaloInvalido(tr("Escreva pelo menos um intervalo, por exemplo: 1-3, 4-10"))
    for pedaco in pedacos:
        limpo = pedaco.replace(" ", "").replace("–", "-").replace("—", "-")
        try:
            if "-" in limpo:
                inicio_txt, fim_txt = limpo.split("-", 1)
                inicio = int(inicio_txt) if inicio_txt else 1
                fim = int(fim_txt) if fim_txt else total
            else:
                inicio = fim = int(limpo)
        except ValueError:
            raise IntervaloInvalido(tr("Não entendi “{pedaco}”. Use números, como 1-3 ou 5.").format(pedaco=pedaco)) from None
        if inicio < 1 or fim > total:
            raise IntervaloInvalido(tr("“{pedaco}” está fora do documento, que vai da página 1 à {total}.").format(pedaco=pedaco, total=total))
        if inicio > fim:
            raise IntervaloInvalido(tr("Em “{pedaco}”, o começo é maior que o fim.").format(pedaco=pedaco))
        grupos.append(list(range(inicio - 1, fim)))
    return grupos


def grupos_a_cada(total: int, tamanho: int) -> list[list[int]]:
    """Divide em grupos de `tamanho` páginas (o último pode ser menor)."""
    if tamanho < 1:
        raise IntervaloInvalido(tr("O número de páginas por arquivo precisa ser pelo menos 1."))
    return [list(range(i, min(i + tamanho, total))) for i in range(0, total, tamanho)]


def descrever(indices: list[int]) -> str:
    """[0,1,2,5] -> "1-3, 6" (contando a partir de 1, para mostrar ao usuário)."""
    partes = []
    inicio = anterior = None
    for i in sorted(indices):
        if inicio is None:
            inicio = anterior = i
        elif i == anterior + 1:
            anterior = i
        else:
            partes.append(f"{inicio + 1}" if inicio == anterior else f"{inicio + 1}-{anterior + 1}")
            inicio = anterior = i
    if inicio is not None:
        partes.append(f"{inicio + 1}" if inicio == anterior else f"{inicio + 1}-{anterior + 1}")
    return ", ".join(partes)
