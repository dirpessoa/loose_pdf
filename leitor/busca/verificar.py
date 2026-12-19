"""Teste da busca inteligente, usado pelo instalador e pelo diagnostico.bat.

Uso: python -m leitor.busca.verificar

Confere o dicionário de sinônimos e o modelo de significado (impressão
digital), o cálculo dos radicais e se o modelo entende o sentido das frases.
Termina com código 0 se tudo funcionou.
"""
from __future__ import annotations

import sys
import time


def main() -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    ok = True

    from leitor.busca.radical import disponivel, radical

    if disponivel() and radical("contratacoes") == radical("contrato"):
        print("variações das palavras: OK")
    else:
        print("variações das palavras: SÓ SINGULAR E PLURAL (falta o snowballstemmer; rode o instalar.bat de novo)")
        ok = False

    from leitor.busca import sinonimos

    try:
        inicio = time.perf_counter()
        dicionario = sinonimos.carregar()
        achou = "locação" in dicionario.de("aluguel")
        print(f"sinônimos: {len(dicionario)} palavras, conferidos em {time.perf_counter() - inicio:.1f}s"
              f"{'' if achou else ' (MAS A CONSULTA FALHOU)'}")
        ok = ok and achou
    except sinonimos.ErroSinonimos as erro:
        print(f"sinônimos: PROBLEMA: {erro}")
        ok = False

    from leitor.busca import servico

    motivo = servico.motivo_sem_significado()
    if motivo:
        print(f"busca por significado: INDISPONÍVEL ({motivo})")
        return 3
    import numpy as np

    from leitor.busca.significado import ErroModeloBusca

    try:
        inicio = time.perf_counter()
        modelo = servico.modelo()
        print(f"modelo de significado carregado e conferido em {time.perf_counter() - inicio:.1f}s")
    except ErroModeloBusca as erro:
        print(f"busca por significado: PROBLEMA NO MODELO: {erro}")
        return 3
    pergunta = modelo.vetores(["multa por atraso no pagamento"], tipo="query")[0]
    trechos = modelo.vetores(
        [
            "O locatário que pagar depois do vencimento terá de pagar 10% de penalidade.",
            "As roseiras devem ser podadas no fim do inverno.",
        ]
    )
    perto, longe = (trechos @ pergunta).tolist()
    inicio = time.perf_counter()
    modelo.vetores(["frase de teste para medir o tempo do modelo"] * 32)
    por_segundo = 32 / max(time.perf_counter() - inicio, 1e-6)
    if perto > longe and np.isfinite(perto):
        print(f"busca por significado: OK (parecença {perto:.2f} contra {longe:.2f}; {por_segundo:.0f} trechos/s)")
    else:
        print(f"busca por significado: RESULTADO ESTRANHO ({perto:.2f} contra {longe:.2f})")
        ok = False
    print("BUSCA OK" if ok else "BUSCA COM PROBLEMAS")
    return 0 if ok else 4


if __name__ == "__main__":
    sys.exit(main())
