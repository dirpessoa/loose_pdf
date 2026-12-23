# Loose PDF

Leitor e organizador de PDFs que funciona **sem internet**. Nenhum arquivo sai do seu computador.

Copyright © 2026 Diego Pessoa. Software livre, com a licença **GNU AGPL versão 3 ou posterior** (arquivo
`LICENSE`). Vem sem nenhuma garantia. Código-fonte: https://github.com/dirpessoa/loose_pdf. Veja "Licença".

Versão atual: **0.13**. As novidades de cada versão estão no fim, em "Histórico de versões".

## O que ele faz

- **Ler:** rolagem contínua, zoom (Ctrl + roda do mouse), "Ajustar à largura", miniaturas e busca no texto (Ctrl+F).
  - **Reabre onde você parou:** cada arquivo volta na página e no zoom em que estava.
  - **Modo noturno** (Ctrl+Shift+N): fundo escuro e letra clara, só na tela (o arquivo não muda).
  - **Tela cheia** (F11; Esc sai): só a página na tela.
- **Vários documentos em abas:** cada PDF abre numa aba, em cima das páginas. Cada aba guarda a sua página,
  o zoom, o desfazer, os marcadores e as anotações.
  - **Ctrl+Tab / Ctrl+Shift+Tab** trocam de aba; **Ctrl+W** (ou o **✕** da aba, ou o botão do meio do mouse)
    fecha; o botão direito numa aba tem "Fechar as outras abas" e "Comparar".
  - Abrir um arquivo que já está aberto só mostra a aba dele.
  - Com o programa aberto, um duplo clique num PDF (ou "Abrir com") abre o arquivo numa aba nova da mesma
    janela.
- **Imprimir** (Ctrl+P): todas as páginas, a atual ou um intervalo; cada página é ajustada ao papel (e girada,
  se estiver deitada).
- **Visualizar impressão** (Arquivo, Ctrl+Shift+P): mostra as páginas como vão sair no papel, com o formulário
  preenchido e as anotações. Os botões de cima: ajustar à largura ou à página, aumentar e diminuir, ir de
  página em página, **retrato ou paisagem**, uma página, duas lado a lado ou todas, **configurar a página**
  (papel e margens) e **Imprimir** (abre a caixa de impressão, com as mesmas escolhas de papel). A prévia
  usa uma resolução menor para ser rápida; o papel sai na resolução normal.
- **Ler em voz alta** (F9), com as vozes do próprio Windows (sem internet):
  - lê a partir do alto da tela; com um trecho selecionado, só o trecho; pelo botão direito, **Ler em voz alta
    a partir daqui**;
  - a frase que está sendo lida fica marcada em azul e a tela acompanha;
  - **F9** pausa e continua; **Esc** (ou Shift+F9) para; a faixa da leitura tem a **velocidade** e a **voz**
    (a voz em português é escolhida sozinha, se houver);
  - páginas escaneadas precisam do OCR antes (OCR > Tornar pesquisável).
- **Comparar duas versões** (Arquivo > Comparar com outra versão): veja abaixo.
- **Exportar** (Arquivo > Exportar):
  - **páginas como imagem** (PNG ou JPG, 96 a 300 dpi), todas, a atual ou um intervalo;
  - **o texto em Markdown** (bom para o NotebookLM):
    - **títulos em níveis:** cada marcador vira um título do nível dele (marcador de nível 1 = `##`, nível 2 =
      `###`, e assim por diante; o `#` é o nome do documento). Sem marcadores, o programa pode **reconhecer os
      títulos** como no índice automático (sumário impresso, letra maior, negrito, numeração), sem mudar o PDF;
    - **imagens descritas pelo OCR inteligente:** cada imagem (print de tela, diagrama, foto) entra no lugar
      dela, numa citação (`>`), com o **tipo** de imagem (print de tela ou formulário, tabela, imagem com texto,
      foto ou diagrama), o **texto** que aparece nela com o papel de cada parte (título, campos "Rótulo: valor",
      listas, tabelas) e o que está **em destaque** (molduras e marcas coloridas, como o retângulo vermelho
      que aponta um botão). Leva alguns segundos por imagem; o que já foi lido fica na memória do OCR e não é
      lido de novo. Ícones pequenos, fundos e logotipos repetidos em várias páginas ficam de fora; a mesma
      imagem repetida entra como "a mesma imagem 3";
    - **páginas escaneadas:** usam o texto do OCR (e podem ser lidas na hora, se ainda não foram).
- **Diminuir o tamanho** (Arquivo): salva uma cópia menor (imagens recomprimidas, fontes reduzidas). Num PDF
  escaneado de 17 MB, a cópia ficou com cerca de 1 MB. Se não der para diminuir, ele avisa e não salva nada.
- **Links:** clique num link para ir ao destino (a mãozinha aparece em cima dele). **Alt+←** (ou o botão
  "voltar" do mouse) volta para onde você estava. Links para fora do documento (sites, outros arquivos)
  não são abertos, por segurança: o programa mostra o endereço e deixa copiar.
- **Busca inteligente** (Ctrl+Shift+F): acha também outras formas da palavra, sinônimos e trechos sobre o
  mesmo assunto (veja abaixo).
- **Marcadores** (o índice do documento, em níveis, como no Foxit): crie à mão (Ctrl+B), gere
  automaticamente a partir do sumário ou dos títulos e, se quiser, ponha no PDF uma página de sumário com
  links (veja abaixo).
- **Selecionar e copiar:** arraste sobre o texto e use Ctrl+C (ou o botão direito).
- **Organizar páginas:**
  - girar, excluir, extrair para um PDF novo;
  - reordenar arrastando as miniaturas;
  - inserir outro PDF antes ou depois de uma página;
  - unir vários PDFs num só (Arquivo > Unir PDFs);
  - separar em vários arquivos (a cada N páginas, por intervalos como `1-3, 4-10` ou uma página por arquivo).
- **Anotar:**
  - **Destacar, sublinhar ou tachar:** escolha na setinha do botão "Destacar", junto com a **cor** (amarelo,
    verde, azul, rosa ou laranja), e arraste sobre o texto (em página escaneada, marca a área);
  - **Nota:** escolha "Nota" e clique na página; passe o mouse por cima para ler, dê dois cliques para editar;
  - **Caixa de texto:** escolha "Texto" e clique na página (ou arraste para escolher a largura); o texto
    aparece escrito na página; dois cliques para mudar;
  - botão direito numa anotação para excluir.
  - **Lista de anotações** (F7, aba "Anotações" do painel da esquerda): todos os destaques, notas e caixas de
    texto, por página, com o trecho marcado. Clique para ir até cada um; **Exportar** salva a lista em
    Markdown.
- **Preencher formulários** (PDFs com campos para responder): os campos aparecem com fundo azul claro.
  - **Campo de texto:** clique e escreva. **Enter** confirma, **Tab** passa para o próximo campo de texto
    (**Shift+Tab** volta), **Esc** desiste. Nos campos de várias linhas, Enter pula linha e **Ctrl+Enter**
    confirma. Clicar fora também confirma.
  - **Caixa de marcar:** um clique marca, outro desmarca. **Botões de opção** (escolher um entre vários):
    clique no escolhido; os outros do grupo se desmarcam.
  - **Listas e caixas de escolha:** clique e escolha no menu (a escolha atual vem marcada e aparece na dica
    ao passar o mouse). Se o campo aceitar, há "Digitar outro valor".
  - Cada campo preenchido é um passo do **Ctrl+Z**. Salve (Ctrl+S) para gravar as respostas no arquivo;
    elas aparecem em qualquer outro leitor de PDF.
  - Menu **Formulário:** **Ir para o próximo campo vazio** (Ctrl+Shift+E), **Limpar o formulário** (apaga
    as respostas) e **Fixar as respostas** (os campos viram parte da página e ninguém mais muda; bom para
    mandar o formulário pronto; use "Salvar como" para manter o original preenchível). **Mostrar os campos
    em azul** liga e desliga o fundo azul.
  - Os campos só respondem ao clique com a ferramenta **Selecionar** (com "Destacar", por exemplo, o clique
    marca o texto como antes).
  - **O que não acontece, por segurança:** o programa não roda os programas (JavaScript) que alguns
    formulários trazem. Por isso, contas automáticas (um total que se soma sozinho), formatação de datas e
    conferências de campo não acontecem: preencha o valor final. Botões que mandam os dados para algum
    endereço não são executados. Campos de **assinatura digital** ainda não são assinados.
  - **Campo que "não aceitava" a mudança** (o valor antigo voltava, ex.: a data de um REG do Word): alguns
    PDFs guardam o valor do campo em dois lugares, e o programa lia o antigo. Desde a 0.9.3 o valor repetido é
    tirado ao preencher, e a mudança fica (também ao limpar o formulário).
  - **Formulário dinâmico (XFA):** um tipo antigo da Adobe, usado por alguns órgãos públicos. Se o PDF for
    só XFA, ele não tem campos comuns e o programa avisa (use o Adobe Reader). Se tiver os dois tipos, a parte
    XFA é tirada no primeiro preenchimento, para outros programas mostrarem as respostas novas.
  - Campos marcados como **bloqueados** pelo próprio PDF não mudam.
- **Desfazer e refazer** tudo (Ctrl+Z / Ctrl+Y), até 40 passos.
- **OCR (ler texto de imagens e páginas escaneadas)**, no menu **OCR**:
  - **Ler texto desta página** (Ctrl+Shift+O) ou de todas as páginas: o texto aparece no painel da direita;
  - **Ler área:** escolha "Ler área" na barra e arraste um retângulo (ótimo para prints de tela);
  - **Tornar pesquisável:** põe o texto lido no próprio PDF, invisível, sobre a imagem. A página continua
    igual, mas dá para buscar (Ctrl+F), selecionar e copiar, aqui e em outros leitores. Depois, salve.

## Comparar duas versões

Menu **Arquivo > Comparar com outra versão** (ou o botão direito na aba de outro documento aberto). Escolha a
outra versão: um documento aberto em outra aba ou um arquivo do computador.

- As diferenças aparecem no painel **Diferenças**, por página, e ficam marcadas nas páginas:
  - **laranja:** o trecho mudou ("30 dias úteis" virou "45 dias corridos");
  - **verde:** só existe neste documento;
  - **vermelho:** só existe no outro (um tracinho mostra onde o texto falta aqui).
- Clique numa diferença (ou use **Anterior / Próxima**) para ir até ela.
- **Ver no outro arquivo:** abre a outra versão numa aba, no mesmo trecho, com as diferenças marcadas nela
  também.
- **Exportar:** salva a lista de diferenças em Markdown.
- Diferenças só de quebra de linha, espaços, palavra partida com hífen, aspas curvas ou retas não contam.
- Se você mudar o documento depois de comparar (excluir uma página, por exemplo), a comparação se refaz sozinha.
- Com mudanças ainda não salvas, escolher o próprio arquivo compara o que você mudou com a versão salva.
- Compara o texto: imagens e desenhos não entram. Páginas escaneadas precisam do OCR antes.

## Segurança dos documentos

- **Aviso de PDF arriscado:** ao abrir, o programa olha o arquivo (em segundo plano). Se ele traz programas
  embutidos (JavaScript), ações que rodam sozinhas, comandos para abrir outros programas, formulários que
  mandam dados para fora ou anexos, aparece uma faixa amarela. O Loose PDF não executa nada disso; a
  faixa serve para você tomar cuidado ao abrir o arquivo em outros programas. Menu **Segurança > O que este
  PDF traz** mostra os detalhes.
- **Salvar com senha** (Segurança ou Arquivo): protege o PDF com senha (AES-256). A janela mostra se a senha
  é forte. **Tirar a senha** salva uma cópia sem ela.
- **Limpar antes de enviar** (Segurança): salva uma cópia sem informações escondidas (autor, programa que
  criou, datas), sem programas e ações automáticas, sem anexos, sem links para fora, sem miniaturas guardadas
  e sem versões antigas guardadas dentro do arquivo. Opções: **apagar todas as anotações** (destaques, notas,
  caixas de texto) e apagar texto invisível. O documento aberto não muda.
- **Tarja de verdade** (Segurança > Tarjar): arraste sobre o que quer esconder (com Shift, uma área livre) e
  depois **Aplicar as tarjas**: o texto, o pedaço das imagens e os desenhos debaixo são apagados do arquivo,
  não só cobertos. **Tarjar tudo que for igual** marca de uma vez um texto ou um tipo de dado (CPF, CNPJ,
  e-mail, telefone, CEP). Ao salvar com tarjas ainda não aplicadas, o programa avisa.

## OCR com interpretação

O painel "Texto reconhecido" (F6) mostra o texto em dois modos:

- **Estrutura:** títulos, parágrafos, listas, tabelas (com ou sem bordas), campos de formulário
  ("Rótulo: valor"), duas colunas na ordem certa e trechos dentro de molduras coloridas (como os
  retângulos vermelhos que destacam campos em prints de manuais). Sai em Markdown.
- **Texto simples:** só o texto, na ordem de leitura.

Outros detalhes:

- **Palavras duvidosas** ganham "(?)" (dá para desligar no painel).
- **Avisos:** imagem de resolução baixa, página sem texto, muitas dúvidas.
- **Página deitada, de cabeça para baixo ou torta:** o OCR percebe e lê do jeito certo.
- **Copiar** e **Salvar** (Markdown ou texto) o resultado de todas as páginas lidas.
- **Memória:** cada página é lida uma vez só; ler de novo é instantâneo. Fica em
  `%LOCALAPPDATA%\LoosePDF\ocr_cache` e pode ser apagada no menu OCR.
- **Velocidade:** alguns segundos por página no processador; menos, com a placa de vídeo (menu OCR >
  Usar a placa de vídeo). O instalador testa os dois e liga a placa só se ela ler igual e mais rápido. Se a
  placa der problema no meio de uma leitura, o OCR volta sozinho para o processador. O painel mostra onde
  cada página foi lida e quanto tempo levou.
- Tudo roda no computador, sem internet. Modelos PP-OCRv6 do PaddleOCR (licença Apache 2.0);
  origem e impressões digitais em `modelos\LEIA-ME.txt`.

## Busca inteligente

Menu **Editar > Busca inteligente** (Ctrl+Shift+F) ou o botão na barra. Digite uma palavra ou frase e tecle
Enter. Os resultados vêm em três grupos:

- **Exatas:** o que você digitou, sem diferenciar maiúsculas e acentos ("condominio" acha "Condomínio").
- **Variações e sinônimos:**
  - outras formas da palavra: "contrato" acha "contratos", "contratação", "contratado";
  - palavra incompleta: "contrat" acha todas as que começam assim;
  - sinônimos: "aluguel" acha "locação"; "reunião" acha "assembleia";
  - com várias palavras: trechos em que todas aparecem perto, mesmo fora de ordem ("multa atraso").
- **Por significado:** trechos sobre o mesmo assunto, mesmo sem nenhuma das palavras ("penalidade por
  atraso" acha "sanção pecuniária" e "cobrança de juros"). Mostra a parecença de cada trecho.

Outros detalhes:

- Clique num resultado para ir até ele; **Próximo / Anterior** (ou Enter de novo) andam pela lista.
- O painel mostra também quais variações e sinônimos foram procurados.
- **Páginas escaneadas** entram na busca depois de passar pelo OCR (Ler texto de todas as páginas).
- **Velocidade:** a busca por palavras fica pronta em segundos. A por significado precisa calcular cada
  trecho uma vez (num livro de 300 páginas, alguns segundos a meio minuto); depois vem da memória.
- **Memória:** `%LOCALAPPDATA%\LoosePDF\busca_cache`; pode ser apagada em Editar > Apagar a memória da busca.
- Se você mudar as páginas (mover, excluir, inserir, OCR), a busca se refaz sozinha.
- Tudo roda no computador. Modelo de significado multilingual-e5-small (licença MIT) e sinônimos do projeto
  VERO do LibreOffice (licença LGPL); origem e impressões digitais em `modelos\busca\LEIA-ME.txt`.

## Marcadores (índice do documento)

Ficam na aba **Marcadores** do painel da esquerda (F5), ao lado das miniaturas. São gravados no próprio
PDF, no formato padrão: outros leitores (Foxit, Acrobat, o navegador) também mostram.

- **Ir até o trecho:** clique no marcador.
- **Criar:** deixe o trecho no alto da tela e tecle **Ctrl+B** (ou o botão **Novo**). O nome sugerido é o
  texto escolhido ou a primeira linha do alto da tela; dá para mudar.
  - **Pelo botão direito:** selecione um trecho do texto, clique com o botão direito e escolha **Criar
    marcador com este texto**. O marcador leva o texto como nome e aponta para o trecho. Sem seleção, a
    opção **Criar marcador aqui** usa a linha clicada.
  - **Dentro:** cria um marcador um nível abaixo do escolhido (por exemplo, uma seção dentro de um capítulo).
- **Organizar:**
  - arraste para mudar a ordem ou para pôr um marcador dentro de outro;
  - **◀ / ▶** (ou Shift+Tab / Tab) sobem ou descem um nível;
  - **Renomear** (F2), **Excluir** (Delete) e, no botão direito, **Destino aqui** (aponta para o ponto do
    alto da tela).
- **Gerar índice automaticamente** (botão **Gerar índice** ou menu **Marcadores**). O programa procura, nesta
  ordem:
  1. o **sumário impresso** do documento ("Sumário", "Índice"): cada linha vira um marcador, ligado à página
     certa mesmo quando a numeração impressa não bate com a do PDF (capa e páginas iniciais);
  2. os **títulos**, pelo tamanho e estilo da letra e pela numeração ("1.2 Objetivos", "Capítulo 3").
     Cabeçalhos, rodapés, números de página, tabelas, listas de endereços (referências) e itens de lista
     que só começam em negrito ("Natação: ...") ficam de fora.
     - O negrito vem do nome da fonte ("Arial-Bold"). Quando a fonte não tem nome (PDFs salvos do Chrome ou
       do Edge, por exemplo), o programa desenha um pedaço de cada fonte e mede a grossura do traço das
       letras: a fonte com traço bem mais grosso que o do texto comum conta como negrito.

  Páginas escaneadas entram com o texto lido pelo OCR (leia as páginas antes). Antes de gravar, uma janela
  mostra o resultado: dá para conferir clicando em cada item, desmarcar o que não quiser, mudar nomes e
  escolher entre o sumário e os títulos.
- **Página de sumário** (botão **Sumário** ou menu **Marcadores**): põe no PDF uma página com os marcadores,
  em níveis, com pontilhado e número da página. Cada linha é um link para o trecho: clique nela (aqui ou em
  outro leitor de PDF). Os números são os da página no PDF (os mesmos do campo "Página" do programa).
  - **Trocar:** se o PDF já tem uma página de sumário feita pelo programa, inserir de novo oferece trocar a
    antiga pela nova, no mesmo lugar (bom depois de mudar os marcadores).
  - **Excluir:** menu **Marcadores > Excluir página de sumário**, a setinha do botão **Sumário** ou o botão
    direito na própria página. O marcador do sumário sai junto. Vale também para sumários feitos pelas
    versões 0.4.0 e 0.4.1.
- Ao **excluir páginas**, os marcadores delas saem junto. Ao **unir** PDFs, cada arquivo vira um marcador,
  com os marcadores que ele já tinha dentro.
- Tudo tem desfazer (Ctrl+Z). Depois, salve (Ctrl+S).
- Marcadores que apontam para fora do documento (um site, outro arquivo) são mantidos, mas o programa não os
  abre, por segurança.

## Como instalar (uma vez só)

1. Dê dois cliques em **`instalar.bat`**.
2. Espere terminar (na primeira vez ele baixa cerca de 150 MB). No fim, ele testa a janela, o OCR (no
   processador e na placa de vídeo) e a busca.
3. Aparece o atalho **Loose PDF** na Área de Trabalho e no menu Iniciar. O programa também passa a
   aparecer no **"Abrir com"** dos PDFs (botão direito num PDF) e em **Configurações > Aplicativos**.
4. No fim, ele pergunta se você quer usar o Loose PDF como **leitor padrão de PDF**. O Windows não
   deixa um programa fazer isso sozinho: se você disser sim, abre a tela do Windows; em ".pdf", escolha
   "Loose PDF".

Tudo isso fica só no seu usuário do Windows e não precisa de administrador.

**Atualizando para a versão 0.6 (troca de nome):** feche o programa e rode o `instalar.bat` uma vez.
Ele leva as bibliotecas e as memórias para o nome novo (sem baixar nada de novo), troca os atalhos, o
"Abrir com" e o registro nos aplicativos, e apaga os do nome antigo. As preferências (onde você parou em
cada arquivo, cores, voz...) são trazidas na primeira vez que o programa abre. Se o Super PDFReader era o
seu leitor padrão de PDF, o Windows pede para escolher de novo: no fim, o instalador abre a tela certa.
O arquivo `super_pdfreader.ico` desta pasta não é mais usado e pode ser apagado.

**Atualizando da versão 0.4:** não precisa instalar nada para as funções novas: espere o Google Drive
sincronizar, feche o programa e abra de novo. Para ganhar o atalho no menu Iniciar, o "Abrir com" e o
desinstalador, rode o `instalar.bat` mais uma vez (ele reaproveita as bibliotecas e só refaz os testes).

**Desinstalar:** Configurações > Aplicativos > Loose PDF > Desinstalar, ou o **`desinstalar.bat`**
desta pasta. Ele tira os atalhos, o "Abrir com", o registro nos aplicativos e as bibliotecas, e pergunta se
apaga também as memórias e as preferências. Seus PDFs e esta pasta ficam como estão.

**Atualizando da versão 0.2:** rode o `instalar.bat` de novo. Ele troca o `onnxruntime` pela versão que
também usa a placa de vídeo (`onnxruntime-directml`) e instala o `snowballstemmer` (variações das
palavras): cerca de 30 MB. Depois testa o OCR no processador e na placa de vídeo e escolhe o mais rápido.
Precisa do Python 3.12 ou mais novo (o 3.13 que o instalador pôs da outra vez serve).

O instalador usa o Python que já está no computador. Se só houver o do Anaconda, ele usa um modo
compatível. Se não houver nenhum, ele oferece instalar o Python oficial pelo `winget`.

## Compilador: um Markdown por subpasta

Um segundo programa, que vem junto: **Loose PDF - Compilador** (no menu Iniciar, ou o `compilar.bat` desta
pasta). Ele junta os PDFs de cada subpasta num arquivo Markdown (.md), pronto para subir no NotebookLM
(cada .md vira uma fonte).

**Guia do Compilador:** botão **Guia (F1)** na janela do Compilador, com o passo a passo resumido (abre
sozinho na primeira vez).

1. Escolha a **pasta com as subpastas** (ex.: "Corporativo Desktop") e a **pasta onde gravar os .md**.
2. Em **"Como gerar os .md"**, escolha:
   - **Um .md por subpasta:** junta os PDFs de cada pasta (veja o nível abaixo).
   - **Um .md para cada PDF:** cada PDF da pasta escolhida e das subpastas (todos os níveis) vira um .md
     com o nome dele (ex.: "IT-001 REV 3.pdf" vira "IT-001 REV 3.md"). O nível não aparece; a separação em
     pastas pode ir até o último nível (assim os .md repetem as pastas dos PDFs). PDFs com o mesmo nome em
     pastas diferentes ganham o caminho ("ADM 1 - Manual.md"). Quando um PDF sai da pasta (ou vem uma
     revisão nova, com outro nome), o .md antigo dele fica como sobra, e o Compilador oferece apagar.

   No modo por subpasta, escolha o **nível das subpastas** que vira um .md (de 1 a 10):
   - **Nível 1:** cada subpasta da pasta escolhida vira um .md, com tudo o que está dentro dela
     (ex.: "ADM 1\Cadastros\x.pdf" entra em "ADM 1.md").
   - **Nível 2:** cada subpasta das subpastas vira um .md, com o nome dela
     (ex.: "ADM 1\Cadastros\x.pdf" entra em "Cadastros.md").
   - **Níveis maiores:** o mesmo, mais para dentro. Tudo o que está abaixo do nível escolhido entra no .md
     da pasta daquele nível.
   - **PDFs soltos acima do nível:** viram um .md com o nome da pasta onde estão (ex.: um PDF direto em
     "ADM 1" vai para "ADM 1.md"; um PDF direto na pasta escolhida vai para o .md com o nome dela).
   - **Nomes repetidos:** se duas pastas têm o mesmo nome (ex.: "ADM 1\Cadastros" e "ADM 2\Cadastros"),
     o .md leva o caminho: "ADM 1 - Cadastros.md" e "ADM 2 - Cadastros.md".
3. Se quiser, **separe os .md em pastas** ("Separar em pastas pelo nível"):
   - **"não":** todos os .md ficam direto na pasta de destino (como antes).
   - **Nível 1:** uma pasta para cada subpasta da pasta escolhida. Tudo o que vem de "ADM 1" fica em
     "Destino\ADM 1\" (ex.: "Destino\ADM 1\Cadastros.md"). Bom para fazer um caderno do NotebookLM por pasta.
   - **Nível 2 ou mais:** as pastas repetem as subpastas até esse nível (ex.: "Destino\ADM 1\Cadastros\").
     Não passa do nível dos .md (no modo "um .md para cada PDF", vai até o último nível).
   - **PDFs soltos na própria pasta escolhida:** o .md deles fica direto na pasta de destino.
   - **Nomes repetidos:** só ganham o caminho se ficarem na mesma pasta.
4. Escolha o que entra (as mesmas opções de "Exportar o texto"): imagens descritas pelo OCR, páginas
   escaneadas lidas pelo OCR, fórmulas em LaTeX (com o modelo de IA) e títulos reconhecidos nos PDFs sem
   marcadores. E o **limite de tamanho** de cada .md (veja "Dividir em partes", abaixo).
5. A lista mostra cada .md (onde o arquivo vai ficar, quantos PDFs entram) e, dentro dele, cada PDF com uma
   caixa de marcar e a situação. **Os PDFs marcados são convertidos**; já vêm marcados os que mudaram desde
   a última compilação (veja abaixo). Clique em **Compilar**.

### Acompanhar as atualizações (ITs)

Feito para pastas com muitos documentos que são revisados de vez em quando, como as instruções de
trabalho (ITs): depois da primeira compilação, só o que mudou precisa ser convertido.

- **Verificar alterações:** compara a pasta com o que já foi compilado, sem converter nada (leva segundos,
  mesmo com milhares de PDFs). A lista se atualiza e o quadro de baixo mostra cada alteração.
- **O que ele reconhece:**
  - **nova:** um PDF que nunca foi compilado;
  - **revisada:** o nome mudou só no número da revisão (ex.: "IT_509_REV04_Calib.pdf" virou
    "IT_509_REV05_Calib.pdf", na mesma pasta). Aparece "REV04 → REV05". Reconhece "REV04", "Rev. 4",
    "Revisão 4";
  - **modificada:** mesmo nome, conteúdo diferente;
  - **apagada da pasta:** estava no .md e o arquivo não existe mais (sai do .md);
  - **mudou de nome ou de pasta:** o mesmo conteúdo com outro nome ou em outra pasta (não precisa converter);
  - **precisa converter:** as opções de conversão mudaram.
- **Aviso de revisão duplicada:** se a revisão nova chegou e a anterior continua na pasta, a lista avisa
  ("a revisão anterior (REV04) continua na pasta"): as duas entrariam no .md.
- **Escolher o que converter:** os PDFs que mudaram já vêm marcados. Desmarque o que quiser deixar para
  depois: o .md continua com a versão anterior desse PDF, e ele continua aparecendo como alterado na próxima
  verificação. Marque um PDF sem mudança para convertê-lo de novo. Botões: "Marcar as alteradas" (o padrão),
  "Marcar tudo" (converte tudo de novo, demorado) e "Desmarcar tudo". "Mostrar só o que mudou" esconde o resto.
- **Os .md são sempre gravados por cima:** quando um PDF de um .md muda, o .md inteiro é gravado de novo, no
  mesmo lugar. Os outros PDFs dele entram com a conversão guardada, sem converter de novo.
- **Mudar o nível ou a separação em pastas** também não converte nada: os .md são montados com as
  conversões guardadas.
- **PDF que não entrou** (protegido por senha, estragado): fica desmarcado nas próximas vezes, com o motivo,
  até o arquivo mudar.
- **Salvar relatório...:** grava a verificação num .csv (abre no Excel): cada PDF, a revisão, a pasta, o .md,
  se mudou, a situação e quando foi compilado.

### O registro: "Registro do Compilador.csv"

Fica na pasta dos .md e abre no Excel. Cada compilação acrescenta uma linha por PDF convertido (ou retirado):
data e hora, o que aconteceu ("compilado (novo)", "compilado (revisão nova)", "compilado (modificado)",
"retirado do .md", "não compilado"...), o nome do PDF, a revisão (REV), a pasta, o .md e o detalhe (por
exemplo, "REV04 → REV05"). Se ele estiver aberto no Excel durante a compilação, as linhas ficam guardadas e
entram na próxima vez.

Como fica cada .md:
- **Título:** o nome da pasta (#), o caminho dela, a data e a lista dos PDFs que entraram.
- **Cada PDF é uma seção (##)**, com o caminho do arquivo e o número de páginas; os marcadores do PDF viram
  os títulos de dentro (###, ####...). Os PDFs seguem a ordem natural dos nomes ("Parte 2" antes de "Parte 10").

### Dividir em partes

- **O limite:** "Dividir o .md quando passar de [450.000] palavras ou de [100] MB". Marque um ou os dois.
  Com os dois, basta passar de um deles. O NotebookLM aceita cerca de 500 mil palavras por fonte.
- **Como divide:** o .md que passa do limite é dividido no **menor número de partes** em que cada uma fica
  abaixo do limite, com tamanhos parecidos, cortando entre um PDF e outro. Ex.: um .md de 1,1 milhão de
  palavras com limite de 450 mil vira 3 partes de cerca de 370 mil.
- **Nomes:** o mesmo nome com "_parte" e o número: "ADM 1_parte1.md", "ADM 1_parte2.md"...
- **Avisos em cada parte:** no começo, "Continuação: este arquivo continua o conteúdo de ADM 1_parte1.md" e
  "Continua: o conteúdo continua em ADM 1_parte3.md"; no fim, "Continua em ADM 1_parte3.md". O título também
  diz "parte 2 de 3".
- **Um PDF grande demais para caber numa parte sozinho** é cortado em trechos, sempre entre parágrafos (nunca
  no meio de um parágrafo, de um bloco de código ou de uma fórmula). Cada trecho tem o título
  "(continuação, trecho 2 de 8)", e o índice da parte avisa "começa na parte anterior" / "continua na parte
  seguinte". A janela avisa quais PDFs foram cortados.
- **Mudar o limite** não converte nada: só grava de novo os .md cuja divisão muda. As partes antigas que não
  existem mais são apagadas sozinhas.

O que é bom saber:
- **O que fica na pasta de destino**, além dos .md e do registro: o arquivo `.loose_compilador.json` (cada
  PDF compilado: o conteúdo (SHA-256), o tamanho, a data e quando) e a pasta `.loose_compilador` (a conversão
  de cada PDF). No Windows os dois ficam ocultos. **Não suba essa pasta para o NotebookLM**, só os .md.
  Se apagar os dois, a próxima compilação converte tudo de novo.
- **.md feitos pela versão 0.8:** na primeira verificação, os PDFs que não mudaram desde aquela compilação
  (com as mesmas opções e o mesmo nível) são registrados direto do .md, sem converter de novo.
- O que o OCR e a IA já leram (aqui ou no Loose PDF) fica guardado e não é lido de novo.
- **.md que sobraram:** depois de mudar o nível ou a separação em pastas (ou de apagar uma subpasta), os .md antigos que não fazem mais
  parte iriam repetidos para o NotebookLM. Ao terminar, a janela mostra quais são e pergunta se pode
  apagá-los. Só apaga .md que o próprio Compilador criou naquela pasta de destino, e as pastas que ficarem
  vazias por causa disso (uma pasta com qualquer outro arquivo dentro fica).
- **PDFs com senha** (para abrir), estragados ou sem páginas ficam de fora; a janela avisa quais e por quê.
- **Cancelar** termina o PDF da vez e para; os .md que já ficaram prontos continuam gravados.
- Pastas escondidas (começando com ".") e a própria pasta de destino, se estiver dentro da de origem,
  ficam de fora.

## Compartilhar com outras pessoas (pacote em ZIP)

1. Neste computador (com o Loose PDF já instalado), dê dois cliques em **`gerar_pacote.bat`**.
2. Ele baixa o **Python oficial** (python.org) e confere de dois jeitos: pela impressão digital (SHA-256)
   publicada no site e pela assinatura digital da Python Software Foundation. As bibliotecas são
   conferidas pelo hash de cada arquivo, como no instalador.
3. Ele monta o pacote fora do Google Drive, **testa** o programa com o próprio pacote (janela, OCR e busca)
   e cria **`pacotes\Loose PDF <versão>.zip`** (cerca de 280 MB), com a impressão digital do ZIP num
   `.sha256.txt` ao lado. No fim, abre a pasta com o ZIP.
4. Mande o ZIP (por exemplo, por um link do Google Drive). Dentro dele, o **`COMO INSTALAR.txt`** explica
   o passo a passo para quem recebe; o **`LICENCAS.txt`** lista as licenças do que vai junto.

O que vai no pacote: as pastas `leitor` e `modelos` (sem a IA de páginas difíceis, que ainda não está
pronta), os `.bat`/`.ps1` de instalar, desinstalar e diagnóstico, o ícone, este LEIA-ME, a licença
(`LICENSE`) e a pasta `python`
(o Python e as bibliotecas). Não vão: `logs`, `testes`, as imagens soltas nem nada pessoal.

Como fica no computador de quem recebe:
- **Instalar:** extrair o ZIP e rodar o `instalar.bat`. Ele percebe que é o pacote, não baixa nada, copia
  o programa para `%LOCALAPPDATA%\Programs\Loose PDF`, testa, cria os atalhos e o "Abrir com".
  Não precisa de administrador. Depois, o ZIP e a pasta extraída podem ser apagados.
- **Atualizar:** instalar o ZIP da versão nova do mesmo jeito (substitui a anterior; as preferências ficam).
- **Desinstalar:** Configurações > Aplicativos > Loose PDF > Desinstalar. Tira os atalhos, os registros e a
  pasta do programa, e pergunta se apaga as preferências. Só apaga a pasta do programa instalado pelo pacote
  (confere o caminho exato): nunca a sua pasta do Google Drive.

**Se você instalar o pacote neste computador**, os atalhos passam a abrir a cópia do pacote. Para voltar a
usar a pasta do Google Drive, rode o `instalar.bat` daqui de novo.

**O que pode aparecer para quem recebe:** a tela azul "O Windows protegeu o computador" (o programa não tem
certificado pago): "Mais informações" > "Executar assim mesmo". Desbloquear o ZIP antes de extrair
(botão direito > Propriedades > Desbloquear) evita as perguntas do Windows a cada arquivo.

## Pacote da Microsoft Store (MSIX)

O Loose está reservado na loja como **LoosePDF** (editor: PersonaApps). O pacote da loja é montado aqui,
no computador pessoal, e enviado no Partner Center.

- **Antes, uma vez só:** instalar o **Windows SDK** com os itens "Windows SDK Signing Tools for Desktop
  Apps", "Windows SDK for UWP Managed Apps" e "Windows App Certification Kit".
- **Montar:** dois cliques em **`gerar_msix.bat`**. Ele:
  1. confere a assinatura da Microsoft nas ferramentas do SDK (MakeAppx, MakePri, SignTool);
  2. monta e testa o programa do mesmo jeito que o pacote ZIP (Python oficial e bibliotecas conferidas);
  3. junta o manifesto (`empacotar\msix\AppxManifest.xml`) e os ícones (`empacotar\msix\Assets`);
  4. cria **`LoosePDF_<versão>_x64.msix`** em `%LOCALAPPDATA%\LoosePDF\pacote\loja` (fora do Google Drive,
     que não aceita arquivos .msix; a pasta abre sozinha no fim): é este que vai para a loja (sem assinatura: a loja
     assina com o certificado dela);
  5. cria também a cópia **`..._teste.msix`**, assinada com um certificado de teste que só vale neste
     computador, e instala. Na primeira vez, pede permissão de administrador para o Windows confiar
     nesse certificado.
- **Testar:** abrir "LoosePDF" e "LoosePDF - Compilador" pelo menu Iniciar, abrir um PDF pelo "Abrir com"
  e conferir o OCR e a busca. A cópia de teste sai em Configurações > Aplicativos > LoosePDF.
- **Conferir como a loja confere (opcional):** o **Windows App Certification Kit** (menu Iniciar) testa o
  `.msix` com os critérios da loja.
- **Enviar:** no Partner Center, LoosePDF > Pacotes: enviar o `.msix` sem `_teste`.

Como o programa funciona instalado pela loja:
- **Dois aplicativos no menu Iniciar** (LoosePDF e LoosePDF - Compilador) e o "Abrir com" dos PDFs.
- **A pasta do programa é só de leitura:** os registros de erro vão para `%LOCALAPPDATA%\LoosePDF\logs`
  (o Windows guarda essa pasta junto com o aplicativo e a apaga na desinstalação). As memórias do OCR e da
  busca já ficavam em `%LOCALAPPDATA%\LoosePDF`.
- **A identidade do pacote** (nome `PersonaApps.LoosePDF` e editor `CN=790B3B65-...`) vem do Partner
  Center (LoosePDF > Identidade do Produto) e está no `AppxManifest.xml`; não pode mudar.
- **Versão:** a mesma de `leitor/__init__.py`, com 4 números (0.12.0 vira 0.12.0.0). Cada envio para a
  loja precisa de uma versão maior que a anterior.

## Licença

- **O Loose PDF é software livre:** licença GNU AGPL, versão 3 ou posterior. O texto inteiro está no arquivo
  `LICENSE` e em **Ajuda > Sobre > Ver a licença** (no Compilador, botão **Sobre**).
- **O que isso permite:** qualquer pessoa pode usar, estudar, mudar e passar adiante o programa, inclusive
  vendendo, desde que mantenha a mesma licença e entregue o código-fonte junto (ou diga onde ele está).
- **Por que AGPL:** o Loose usa o PyMuPDF/MuPDF, da Artifex, que tem licença AGPL. Um programa que usa uma
  biblioteca AGPL e é distribuído precisa ter o código aberto com a mesma licença.
- **Sem garantia:** o programa é entregue "como está".
- **Código-fonte:** https://github.com/dirpessoa/loose_pdf (o pacote em ZIP também leva o código inteiro).
- **Bibliotecas e modelos de terceiros:** cada um com a sua licença, listados em `empacotar/LICENCAS.txt`
  (no pacote, `LICENCAS.txt`).

## Idioma

- **Automático** (o padrão): Windows em português abre o programa em português; qualquer outro idioma abre
  em inglês.
- **Para escolher:** Ajuda > **Idioma / Language** > Automático, Português ou English. A troca vale na
  próxima vez que o programa abrir (o Compilador segue a mesma escolha).
- **O que muda:** menus, janelas, mensagens e os textos que o programa escreve nos arquivos (o cabeçalho do
  Markdown exportado, as descrições do OCR, os avisos das partes do Compilador).
- **Compilador em inglês:** as partes se chamam "Nome_part1.md", "Nome_part2.md"... e o histórico fica em
  "Compiler log.csv". Ao trocar de idioma, os PDFs são convertidos de novo na próxima compilação (as
  descrições mudam de língua).
- **Busca por variações e sinônimos:** funciona só com textos em português (o dicionário é em português).
  A busca exata e a busca por significado funcionam com qualquer idioma.
- **Para testar sem mudar a escolha:** a variável de ambiente `LOOSE_IDIOMA=en` (ou `pt`) vale só para
  aquela abertura.

## Como abrir

- Pelo atalho da Área de Trabalho ou do menu Iniciar, ou
- pelo **`abrir.bat`** desta pasta, ou
- com o botão direito num PDF > **Abrir com** > Loose PDF (ou dois cliques, se ele for o leitor padrão), ou
- arrastando PDFs para a janela do programa (cada um abre numa aba; com vários, dá para unir num PDF só).

## Se não abrir

1. Rode o **`instalar.bat`** de novo. Ele agora testa o programa no fim e, se o problema for o Python do
   Anaconda, oferece instalar o Python oficial só para este programa (o Anaconda continua igual).
2. Se ainda não abrir, dê dois cliques em **`diagnostico.bat`**. Ele grava o motivo em `logs\diagnostico.txt`.
3. Quando o programa não consegue abrir, ele também mostra o erro numa caixa de mensagem e grava em
   `logs\erro_ao_iniciar.txt`.

## Onde ficam as coisas

- **Programa:** esta pasta (no Google Drive).
- **Bibliotecas:** `%LOCALAPPDATA%\LoosePDF\venv`, fora do Drive de propósito: são milhares de arquivos
  que o Drive não precisa sincronizar. Para reinstalar do zero, apague essa pasta e rode o `instalar.bat`.
- **Modelos do OCR:** pasta `modelos` (cerca de 30 MB).
- **Modelo de significado e sinônimos:** pasta `modelos\busca` (cerca de 150 MB).
- **Memória do OCR:** `%LOCALAPPDATA%\LoosePDF\ocr_cache` (texto já reconhecido).
- **Memória da busca:** `%LOCALAPPDATA%\LoosePDF\busca_cache` (cálculos da busca por significado).
- **Leitura em voz alta:** o programa grava em `%LOCALAPPDATA%\LoosePDF\voz.ps1` o pequeno script do
  PowerShell que fala com a voz do Windows (e confere o conteúdo dele antes de cada uso).
- **Preferências** (onde você parou, cores, voz, velocidade): no registro do Windows, em
  `HKEY_CURRENT_USER\Software\LoosePDF`.
- **Registro de erros:** `logs\loose_pdf.log`. Se algo der errado, é ali que ficam os detalhes. Na versão
  instalada pela Microsoft Store, fica em `%LOCALAPPDATA%\LoosePDF\logs`.
- **Pacotes montados** (ZIP e Microsoft Store): o ZIP vai para a pasta `pacotes`; o `.msix` da loja, para
  `%LOCALAPPDATA%\LoosePDF\pacote\loja` (o Google Drive não aceita arquivos .msix).

## Segurança

- O programa não acessa a internet.
- A instalação confere a assinatura (hash) de cada biblioteca baixada. Se um arquivo tiver sido trocado no
  servidor, a instalação para.
- Ao salvar, ele grava primeiro um arquivo temporário e só depois troca o original. Se algo falhar no meio,
  o original continua intacto.
- PDF com senha continua protegido pela mesma senha depois de salvo.
- Antes de usar os modelos do OCR e da busca e o dicionário de sinônimos, o programa confere a impressão
  digital (SHA-256) de cada arquivo. Se algum tiver sido trocado ou corrompido, a parte correspondente não
  carrega.
- Os modelos são só dados (formato ONNX, sem código) e foram inspecionados: usam apenas operações padrão.
- A memória da busca guarda só números (formato .npy) e é lida sem permitir código embutido.
- Para as bibliotecas, foram escolhidas versões com algumas semanas de uso, não as lançadas há poucos dias.
- O programa não executa os programas embutidos em PDFs (JavaScript), não abre anexos e não segue links
  para fora do documento; ao abrir, avisa quando o arquivo traz essas coisas.
- **Voz:** a leitura em voz alta usa o PowerShell do próprio Windows (pelo caminho completo, nada vem do
  PATH). O texto do PDF vai para a voz só como dado (em base64, uma frase por linha): nunca vira comando.
- **Janela única:** o pedido "abra este PDF na janela que já está aberta" passa por um canal local que só o
  seu usuário do Windows consegue usar, e a janela confere que cada caminho é de um PDF que existe.

## Próximas fases

1. ~~Leitor e organização de páginas~~
2. ~~OCR com interpretação dentro do programa~~
3. ~~Busca por palavra, sinônimo e significado~~ (o OCR também passou a usar a placa de vídeo)
   - extra: ~~marcadores em níveis, índice automático e página de sumário~~ (esta versão)
4. Interpretação com IA de visão local (placa NVIDIA)
5. ~~Instalador próprio para Windows~~ (versão 0.5: menu Iniciar, "Abrir com", lista de aplicativos e
   desinstalador; sem um .exe, de propósito: um instalador .exe sem assinatura digital é bloqueado pelo
   SmartScreen do Windows, e o `instalar.bat` deixa à vista tudo o que é feito)
6. ~~Compilador para o NotebookLM~~ (versões 0.8 a 0.9.3)
7. ~~Português e inglês, código aberto (AGPL) e polimento~~ (versões 0.10 a 0.12)
8. Microsoft Store: ~~pacote MSIX~~ (versão 0.13); falta a página da loja e o envio

## Para quem for mexer no código

- `leitor/idioma.py`: o idioma da tela. Todo texto que aparece para a pessoa passa por `tr("...")`, escrito em
  português; a tradução fica em `leitor/recursos/traducoes/en.json` (`{"texto em português": "English"}`).
  Texto com valores usa modelo: `tr("{n} páginas").format(n=n)`. Texto novo sem tradução aparece em português
  e fica anotado em `idioma.faltando`; o `testes/fumaca_ingles.py` abre tudo em inglês e acusa o que faltou.
  Não passe por `tr()` os nomes internos (estados, chaves de configuração) nem os dados (dicionários da busca).
- `leitor/compilador.py`: o Compilador (as subpastas, a seção de cada PDF, a divisão em partes, a anotação de
  cada PDF compilado, a verificação das alterações com as revisões (REV), as conversões guardadas, o registro
  .csv e o aproveitamento dos .md da 0.8); `leitor/app_compilador.py`: a janela dele; `compilar.pyw`: o que o
  atalho chama.
- `leitor/ocr/formulas.py`: o LaTeX das fórmulas (limpar o que a IA escreve, o texto legível, quais imagens
  parecem fórmulas); `leitor/dialogo_formula.py`: a janela "Ler fórmula".
- `gerar_msix.bat`, `empacotar/gerar_msix.ps1` e `empacotar/msix/`: o pacote da Microsoft Store (manifesto e
  ícones; os ícones saem do `empacotar/desenhar_icone.py`). `leitor/locais.py` diz onde gravar quando o
  programa roda instalado pela loja.
- `gerar_pacote.bat` e `empacotar/`: o pacote para compartilhar (`gerar_pacote.ps1`, o `COMO INSTALAR.txt` e o
  `LICENCAS.txt` que vão no ZIP). A lista do que entra no pacote é fixa, no começo do `gerar_pacote.ps1`:
  um arquivo novo na raiz do programa precisa entrar nela. A versão do Python e a impressão digital dele
  também ficam lá. O `instalar.ps1` e o `desinstalar.ps1` têm o "modo pacote" (com a pasta `python` e o
  `pacote.txt` ao lado).
- `leitor/documento.py`: o PDF aberto, as operações e o desfazer.
- `leitor/visualizador.py`: a área das páginas (desenho, zoom, seleção, anotações, destaques extras).
- `leitor/miniaturas.py`: a coluna de miniaturas.
- `leitor/janela.py`: menus, barra de ferramentas, abas, busca e a ligação entre as partes;
  `leitor/aba.py`: um documento aberto numa aba (com o seu visualizador, miniaturas e painéis).
- `leitor/app.py` e `leitor/instancia.py`: o começo do programa e a janela única (outros "abrir" mandam os
  arquivos para a janela aberta); `abrir.pyw`: o que os atalhos e o "Abrir com" chamam.
- `leitor/painel_anotacoes.py`: a lista de anotações (ir, editar, excluir, exportar).
- `leitor/seguranca.py`: o que o PDF traz de arriscado, a cópia limpa e as tarjas;
  `leitor/dialogos_seguranca.py`: as janelas de senha, limpeza e "tarjar tudo que for igual".
- `leitor/impressao.py`: a impressão e a visualização de impressão; `leitor/exportar.py`: cópia menor, páginas como imagem e texto em Markdown
  (com `leitor/dialogo_exportar_texto.py`, o diálogo e o trabalho em segundo plano, e `leitor/ocr/descrever.py`,
  a descrição das imagens pelo OCR).
- `leitor/comparar.py`: a comparação de versões (palavras, linhas e o relatório);
  `leitor/painel_diferencas.py`: o painel das diferenças e a comparação em segundo plano.
- `leitor/leitura.py`: o texto em frases para ler em voz alta; `leitor/voz.py`: a voz do Windows (processo à
  parte), a faixa da leitura e o script do PowerShell.
- `leitor/marcadores.py`: leitura e gravação dos marcadores (níveis, destinos, o que fica fechado).
- `leitor/links.py`: os links de cada página e para onde levam (os externos nunca são abertos).
- `leitor/painel_marcadores.py`: a árvore de marcadores (criar, arrastar, renomear, níveis).
- `leitor/indice_automatico.py`: índice automático (sumário impresso, títulos, OCR);
  `leitor/dialogo_indice.py`: a janela de conferência; `leitor/sumario.py`: a página de sumário com links
  (e como achá-la para trocar ou excluir).
- `leitor/dialogos.py`: janelas de separar, unir, senha e nota.
- `leitor/selecao.py` e `leitor/intervalos.py`: seleção de texto e leitura de intervalos.
- `leitor/painel_ocr.py`: painel do OCR, leitura em segundo plano e diálogo "Tornar pesquisável".
- `leitor/painel_busca.py`: painel da busca inteligente e preparação em segundo plano.
- `leitor/busca/`: a busca em si.
  - `texto.py`: acentos, termos e singular; `radical.py`: variações (Snowball, sem depender de acento);
  - `sinonimos.py`: dicionário VERO (só sinônimos diretos); `indice.py`: palavras, trechos e memória dos vetores;
  - `buscador.py`: as três buscas; `significado.py` e `tokenizador.py`: o modelo e-5 (tokenizador próprio,
    sem bibliotecas extras); `verificar.py`: teste rápido (`python -m leitor.busca.verificar`).
- `leitor/ocr/`: o OCR em si.
  - `motor.py`: desenha a página, acha as linhas, descobre o giro, reconhece o texto;
  - `deteccao.py` e `reconhecimento.py`: os dois modelos (com pós-processamento feito em numpy, sem OpenCV);
  - `interpretacao.py`: colunas, títulos, listas, tabelas, campos e destaques;
  - `graficos.py`: linhas retas e molduras coloridas da imagem;
  - `camada_texto.py`: texto invisível no PDF; `cache.py`: memória; `modelos.py`: conferência dos arquivos;
  - `verificar.py`: teste rápido usado pelo instalador (`python -m leitor.ocr.verificar`).
- Testes: `python -m pytest testes` (operações, OCR, busca, marcadores, segurança, exportar, comparar, leitura,
  voz e janela única) e os testes da janela inteira: `python testes/fumaca_janela.py`, `fumaca_ocr.py`,
  `fumaca_busca.py`, `fumaca_marcadores.py`, `fumaca_novidades.py` (funções da 0.5), `fumaca_abas.py`,
  `fumaca_comparar.py` e `fumaca_voz.py` (cada um recebe uma pasta de saída). Os testes da voz usam uma voz de
  mentira e precisam de um PowerShell (o do Windows serve).

Feito com PyMuPDF (licença AGPL), Qt/PySide6 (licença LGPL), ONNX Runtime com DirectML (licença MIT), numpy
e snowballstemmer (licença BSD), os modelos PP-OCRv6 do PaddleOCR (licença Apache 2.0), o modelo
multilingual-e5-small (licença MIT) e os sinônimos do VERO/LibreOffice (licença LGPL). Para uso próprio não há
restrição; se um dia for distribuir o programa, a AGPL exige publicar o código junto.

## Histórico de versões

Versão 0.4: agora com marcadores em níveis (o índice do documento), índice automático e página de
sumário com links. A versão 0.3 trouxe a busca inteligente e o OCR na placa de vídeo.

Versão 0.4.1: o índice automático passou a funcionar também em PDFs salvos do navegador (Chrome, Edge),
como os guias exportados do Perplexity, em que as fontes não têm nome e o negrito só aparece no desenho.

Versão 0.4.2: os links funcionam dentro do programa (clique numa linha da página de sumário para ir ao
trecho; Alt+← volta), dá para criar marcador pelo botão direito sobre o texto selecionado e a página de
sumário pode ser excluída ou trocada por uma nova.

Versão 0.5: vários documentos em abas, comparar duas versões, ler em voz alta, imprimir, modo noturno,
tela cheia, reabrir onde parou, sublinhar, tachar, cores e caixa de texto, lista de anotações, aviso de PDF
arriscado, salvar com senha, limpar antes de enviar, tarja de verdade, diminuir o tamanho, exportar páginas
como imagem e o texto em Markdown. O instalador agora põe o programa no menu Iniciar, no "Abrir com" dos
PDFs e na lista de aplicativos do Windows (com desinstalador).

Versão 0.6: o programa mudou de nome. O **Super PDFReader** agora se chama **Loose PDF**, com ícone novo
(a mão "hang loose"). Suas preferências e memórias vêm junto. Também ficou corrigido um caso em que um
texto reconhecido pelo OCR parecido com código de site (por exemplo `<img ...>`) escondia o resto do
texto no painel.

Versão 0.6.1: **exportar em Markdown** ficou mais completo: as imagens entram descritas pelo OCR
inteligente (tipo, texto e destaques) e os títulos saem em níveis, pelos marcadores ou reconhecidos
automaticamente. O OCR também passou a avisar quando só uma parte de uma linha está em destaque (o botão
Salvar com moldura vermelha ao lado do Cancelar).

Versão 0.7: **preencher formulários**. Os campos do PDF (texto, caixas de marcar, opções, listas) agora
aceitam respostas: clique no campo e escreva. Há também um menu **Formulário** para ir ao próximo campo
vazio, limpar as respostas e fixá-las na página antes de mandar o arquivo.

Versão 0.7.1: **pacote para compartilhar**. O `gerar_pacote.bat` monta um ZIP com o programa, o Python
oficial e as bibliotecas. Quem recebe instala sem internet e sem Python, e desinstala pela lista de
aplicativos do Windows (veja "Compartilhar com outras pessoas").

Versão 0.8: **Compilador** (um segundo programa, no menu Iniciar): junta os PDFs de cada subpasta num arquivo
Markdown, um por subpasta, para o NotebookLM (veja "Compilador: um Markdown por subpasta").
Versão 0.8.1: o Compilador pode separar os .md em subpastas mais fundas (nível 2, 3...), com o nome de cada
pasta, e oferece apagar os .md antigos que sobraram.
Versão 0.8.2: o Compilador pode gravar os .md em pastas, repetindo as subpastas até o nível escolhido (bom para
fazer um caderno do NotebookLM por pasta).
Versão 0.9: o Compilador acompanha as ITs. Ele guarda cada PDF compilado, mostra o que mudou desde a última
compilação (PDF novo, revisão nova pelo número da REV, modificado, apagado), deixa escolher o que converter
(já vêm marcados os que mudaram) e grava o histórico em "Registro do Compilador.csv". Os PDFs sem mudança não
são convertidos de novo.
Versão 0.9.1: o limite de tamanho de cada .md é escolhido na janela (em palavras e/ou em MB); o .md que passa
é dividido no menor número de partes que ficam abaixo do limite, de tamanhos parecidos ("Nome_parte1.md",
"Nome_parte2.md"...), com avisos de continuação.
Versão 0.9.2: a divisão usa o menor número de partes que fica abaixo do limite (antes dividia sempre ao meio).
Versão 0.9.3: **Visualizar impressão** (Ctrl+Shift+P) e correção dos campos de formulário que "não aceitavam"
a mudança (o valor antigo voltava) em PDFs feitos no Word e preenchidos em outro programa.
Versão 0.10: **português e inglês**. O programa e o Compilador seguem o idioma do Windows; para trocar, use
**Ajuda > Idioma / Language** (vale na próxima abertura). Veja "Idioma".
Versão 0.11: **código aberto** (licença GNU AGPL). A tela **Ajuda > Sobre** mostra a licença, o endereço do
código e as licenças de terceiros; o Compilador ganhou o botão **Sobre**. Veja "Licença".
Versão 0.12: **Ajuda > Guia rápido (F1)** com as tarefas principais; boas-vindas na tela inicial na primeira
vez; em "Abrir recente", arquivos com o mesmo nome mostram também a pasta.
Versão 0.13: **pacote da Microsoft Store** (`gerar_msix.bat`). Veja "Pacote da Microsoft Store (MSIX)".
Versão 0.13.1: no pacote da loja, o **duplo clique num PDF** (e o "Abrir com") abre o arquivo; antes abria
só o programa, vazio.
Versão 0.14: o Compilador pode fazer **um .md para cada PDF** ("Como gerar os .md"); a lista dos PDFs ficou
bem maior (as opções foram para cima dela, a janela abre maior e lembra o tamanho). Quando a placa de vídeo
falha no meio do OCR (por exemplo, sem memória), o OCR passa para o processador sem erro; e o teste do
gerar_pacote não reprova mais o pacote só porque a placa falhou.
Versão 0.15: **Guia do Compilador** (botão Guia, F1), com o passo a passo de cada opção. Os dois guias ficam
dentro do programa e podem ser salvos em PDF ("Salvar como PDF..."). **Relatar um problema ou sugerir
melhoria** (menu Ajuda e botão no Compilador): mostra o e-mail de suporte (loosepdf.support@gmail.com) e o
endereço dos relatos no GitHub para copiar, e as informações técnicas (versão, Windows, últimas linhas do
registro, sem o nome do usuário) para colar na mensagem. O programa não envia nada.
