"""Cuidados ao montar Markdown com texto lido de uma página (OCR ou IA).

O texto vem do PDF, então pode conter qualquer coisa. No Markdown, um trecho como
<img src=...> vira HTML: no painel do programa isso faz o resto do texto sumir, e
outros visualizadores de Markdown poderiam carregar imagens. Por isso o texto lido
passa por escapar_markdown() antes de entrar no Markdown (as marcações que o
próprio programa põe, como "#", "|" e "**", não passam).
"""
from __future__ import annotations


def escapar_markdown(texto: str) -> str:
    """Faz "<", "\\" e "![" aparecerem como texto comum no Markdown (sem virar HTML, escape ou imagem)."""
    return texto.replace("\\", "\\\\").replace("<", "\\<").replace("![", "!\\[")


def escapar_celula(texto: str) -> str:
    """Texto de uma célula de tabela em Markdown (sem quebras de linha e com "|" escapado)."""
    return escapar_markdown(" ".join(texto.split())).replace("|", "\\|")
