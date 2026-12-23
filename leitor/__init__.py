"""Loose PDF: leitor e organizador de PDFs que funciona sem internet."""

NOME = "Loose PDF"
# Nome interno, sem espaço: pasta de dados no computador (%LOCALAPPDATA%\\LoosePDF), chave das
# preferências no registro do Windows e canal da janela única.
IDENTIFICADOR = "LoosePDF"
# Até a versão 0.5 o programa se chamava Super PDFReader: as preferências são trazidas desse nome
# na primeira vez (leitor/app.py) e o instalador leva a pasta de dados para o nome novo.
IDENTIFICADOR_ANTIGO = "SuperPDFReader"
__version__ = "0.15.0"

# Direitos autorais e licença (o texto inteiro está no arquivo LICENSE, na pasta do programa).
AUTOR = "Diego Pessoa"
ANO = "2026"
LICENCA = "AGPL-3.0-or-later"
CODIGO_FONTE = "https://github.com/dirpessoa/loose_pdf"
# Para relatar erros e sugerir melhorias (Ajuda > Relatar um problema): o programa só mostra os endereços,
# não envia nada nem abre links.
EMAIL_SUPORTE = "loosepdf.support@gmail.com"
RELATOS = CODIGO_FONTE + "/issues"
