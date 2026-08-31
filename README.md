# api-mock-contrato

Mock de API **gerado do contrato** — em biblioteca padrão pura. O contrato declara rotas,
parâmetros e schemas; o mock nasce dele, valida a requisição que recebe, valida a resposta
que manda, simula o fornecedor no dia ruim, verifica conformidade nos dois sentidos, acusa
deriva contra uma resposta real gravada e sabe gravar e reproduzir a interação sem rede.

Sem `requests`, sem `flask`, sem `jsonschema`, sem `responses`. Só `http.server`,
`http.client`, `json`, `re` e `random`.

---

## O problema

O robô depende da API de um fornecedor. O ambiente de homologação desse fornecedor cai numa
quinta-feira à tarde, muda de comportamento sem aviso, ou simplesmente nunca existiu — o
suporte manda um PDF com dois exemplos de payload e deseja boa sorte. Testar contra a API de
produção é lento, frágil e às vezes destrutivo: ninguém quer descobrir um bug de integração
tendo criado 400 pedidos de compra reais.

A saída de sempre é escrever um mock à mão: um `if` no caminho da URL e um dicionário de
resposta fixo. Ele funciona no primeiro dia e envenena o projeto no segundo. Esse mock aceita
qualquer requisição — CNPJ com pontuação, quantidade zero, preço como texto, campo inventado
—, porque validar entrada dá trabalho e não era o objetivo. O robô então passa meses sendo
testado contra um servidor que nunca reclama, o time ganha confiança na suíte verde, e a
primeira recusa de verdade vem do fornecedor, em produção, com uma mensagem de erro genérica.

O segundo veneno é o inverso: o mock à mão devolve o payload que o autor lembrava na hora de
escrever. Ele não obedece a contrato nenhum, então o robô aprende a esperar uma resposta que
não é a de ninguém. E o terceiro é a deriva: o fornecedor renomeia `prazo_entrega` para
`prazoEntrega` no domingo e o robô passa a gravar prazo vazio, sem uma linha vermelha no log.

Este repositório é a versão útil: o contrato é um arquivo, o mock é uma consequência dele, e
o mock é tão rígido quanto o fornecedor deveria ser.

## O que ele faz

### (a) Contrato declarado — `contratos/fornecedor-pedidos.json`

Um subconjunto de OpenAPI em JSON, lido com a biblioteca padrão: componentes reutilizáveis
(`$ref`), rotas com método e caminho parametrizado, parâmetros de caminho/consulta/cabeçalho,
schema de requisição e schema por código de status. Os tipos são nomeados em português
(`objeto`, `lista`, `texto`, `inteiro`, `decimal`, `booleano`) para o arquivo ser legível na
revisão do pull request, que é onde ele importa.

O carregador roda uma checagem de sanidade antes de devolver o contrato: `$ref` órfão, rota
duplicada, parâmetro de caminho não declarado, rota sem resposta 2xx, e a regra que mais pega
coisa — um `texto` com `padrao` precisa de `exemplo`, e esse exemplo precisa casar com o
próprio `padrao`. Contrato quebrado vira mock quebrado.

### (b) Servidor mock gerado do contrato — `api_mock_contrato/servidor.py`

`http.server` com um handler fabricado a partir do contrato. Ele:

1. casa a rota (404 se não existe, 405 se o método está errado);
2. valida cabeçalho, caminho, query e corpo contra os schemas — e **recusa com 400** listando
   cada campo pelo caminho (`corpo.itens[1].preco_unitario`);
3. monta a resposta e **valida a própria resposta** antes de enviar; se o que ele montou não
   obedece ao contrato, devolve `500 mock_incoerente` em vez de mentir;
4. rotas sem manipulador respondem o exemplo gerado do schema — não há payload de resposta
   escrito à mão neste repositório.

### (c) Geração de exemplos — `api_mock_contrato/exemplos.py`

Determinística, com semente fixa. O valor de um campo depende do **caminho** dele, não da
ordem de visita: acrescentar um campo no meio do schema não muda os valores dos vizinhos, e o
diff do teste continua legível. Há teste cruzando gerador e validador nas 15 combinações
rota/status do contrato.

### (d) Modo caos declarado — `caos/dia-ruim.json`

O dia ruim do fornecedor escrito num arquivo, em dois modos, os dois determinísticos:
`roteiro` (a sequência exata de eventos, boa para regressão) e `probabilidade` (chance por
evento, semente fixa). Eventos: `latencia`, `erro_500`, `limite_429` com `Retry-After`,
`truncada` (JSON cortado no meio) e `campo_faltando`.

Os dois últimos violam o contrato de propósito — é o que o fornecedor faz de verdade, e é a
única exceção à regra do item 3 acima.

### (e) Verificação nos dois sentidos — `api_mock_contrato/verificacao.py`

Ida (robô → fornecedor): o robô manda o que promete? Volta (fornecedor → robô): voltou o que
o contrato diz? Quase todo mundo testa só a volta, e só quando quebra. O robô-exemplo se
autoverifica antes de enviar e **não gasta chamada** numa requisição que ele mesmo sabe que
está torta.

### (f) Detector de deriva — `api_mock_contrato/deriva.py`

Entra uma resposta real gravada (`fixtures/`), sai a lista de mudanças com caminho do campo:
`campo_ausente`, `campo_novo`, `renomeado`, `tipo_mudou`, `enum_novo`, `formato_mudou`. A
renomeação é inferida comparando nomes normalizados: some `prazo_entrega`, aparece
`prazoEntrega`, o detector diz que é o mesmo campo com nome novo. Cada deriva é marcada como
QUEBRA ou aviso, para servir de portão de pipeline.

### (g) Gravar e reproduzir — `api_mock_contrato/gravacao.py`

Um transporte que embrulha o HTTP e guarda tudo num cassete JSON, e outro que toca o cassete
sem abrir socket nenhum. O casamento é por método + caminho + hash do corpo, em ordem de
ocorrência: a mesma requisição repetida devolve 429 e depois 200, como aconteceu na gravação.

### Robô-cliente de exemplo — `api_mock_contrato/cliente.py`

Cria pedido, consulta, lista, cancela. Reenvia em 429 respeitando o `Retry-After`, recua no
5xx, tolera resposta truncada e valida toda resposta contra o contrato antes de usar. Não
tenta consertar resposta fora do contrato: prefere falhar alto.

## Como rodar

```bash
python demo.py
python -m unittest discover -s tests -v
```

O demo é determinístico (relógio do mock fixo, semente fixa, roteiro de caos declarado) e não
sai da máquina: o mock sobe em `127.0.0.1` numa porta livre.

## Decisões de projeto

- **O mock recusa entrada inválida.** É a decisão central do repo. Custa código e é a única
  coisa que impede o robô de aprender um contrato que não existe.
- **O mock valida a própria resposta.** Um mock que devolve o que o contrato proíbe é pior
  que nenhum mock, porque tem cara de fonte da verdade.
- **Tipos em português no contrato.** O arquivo é lido por gente na revisão; `decimal` é mais
  claro que `number` para quem não escreve OpenAPI todo dia.
- **Caos declarado, não aleatório.** Falha que não se reproduz não vira teste. Roteiro para
  regressão, probabilidade com semente para varredura.
- **A deriva palpita renomeação.** Comparar nomes normalizados é heurística, e está marcada
  como heurística — mas é a mudança mais comum e a mais cara de descobrir tarde.

## Limitações honestas

- O subconjunto de OpenAPI é pequeno de propósito: sem `oneOf`/`allOf`, sem `securitySchemes`,
  sem callbacks, sem YAML (o contrato é JSON).
- Só HTTP, sem TLS: o mock é para teste local, não para ficar de pé em rede.
- A geração de exemplo não inventa valor que case com uma regex arbitrária — por isso o
  contrato exige `exemplo` em `texto` com `padrao`.
- O detector de deriva olha uma amostra por vez; ele não decide sozinho se a mudança é
  aceitável, só classifica e aponta o caminho do campo.

## Por que isso importa numa vaga de RPA

Integração com API de terceiro é metade do trabalho de um robô, e o ambiente de homologação
do terceiro é a metade que ninguém controla. Saber declarar o contrato, gerar o mock a partir
dele, provocar o dia ruim de propósito e detectar que o fornecedor mudou é a diferença entre
uma suíte que dá confiança e uma suíte que dá conforto. Também é o que permite testar sem
depender de rede — que é o único jeito de um teste de integração rodar em pipeline sem virar
falso vermelho toda semana.

---

MIT. Autor: Matheus Raul. Dados, contrato e fornecedor são fictícios.
