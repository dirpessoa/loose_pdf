"""Abre o Loose PDF - Compilador:  python -m leitor.abrir_compilador

Usado pelo atalho do Compilador no pacote da Microsoft Store (e pelo compilar.pyw)."""

from leitor import idioma

idioma.iniciar()  # antes de carregar a janela: os textos dela saem no idioma escolhido

from leitor.app_compilador import main  # noqa: E402

raise SystemExit(main())
