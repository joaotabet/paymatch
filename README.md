# PayMatch

Conciliação de vendas de cartão com o extrato bancário. Esta primeira versão
cruza os relatórios de vendas da **Stone** e da **Cielo** com os extratos do
**Itaú e do Bradesco** (OFX ou o PDF do internet banking) e aponta:

| Ocorrência | O que significa |
|---|---|
| Taxa acima da contratada | a adquirente descontou mais do que a taxa cadastrada (por produto, bandeira, parcelas e vigência) |
| Prazo acima do contratado | a data prevista de pagamento é depois do prazo contratado (D+N úteis ou corridos) |
| Depósito não encontrado | o líquido do dia não caiu em nenhuma conta |
| Depósito a menor / a maior | caiu um crédito da adquirente na data, mas com valor diferente (aluguel de POS, chargeback, ajuste) |
| Depósito atrasado | o valor certo caiu depois da data prevista |
| Crédito sem venda correspondente | crédito da adquirente no banco sem venda nos arquivos (antecipação, outro período) |
| Cancelamento ou chargeback | estorno descontado dos repasses |
| Venda duplicada | a mesma venda aparece duas vezes |
| Líquido incoerente | bruto − taxa ≠ líquido no próprio arquivo |
| Estabelecimento sem cadastro / Taxa não cadastrada | falta cadastro para auditar |

Precisa do Python 3.11 ou mais novo. Para ler extrato em PDF: `pip install pypdf`.

## Uso rápido

```bash
# 1. dados fictícios (3 postos, ~600 vendas/dia, com erros plantados)
python -m paymatch exemplo dados/

# 2. interface web em http://127.0.0.1:8000
python -m paymatch web -c dados/config.toml
#    Painel → "Importar arquivos" → selecione os CSV e OFX da pasta dados/

# ou, sem interface, um relatório HTML + CSV:
python -m paymatch conciliar dados/ -c dados/config.toml -o saida/
```

Para os dados reais, copie `config.exemplo.toml`, troque os CNPJs, Stonecodes,
números de estabelecimento da Cielo, contas bancárias e as taxas contratadas.

## Interface web

- **Painel**: % conciliado automaticamente (em quantidade e em valor), valor em
  divergência, idade da exceção mais antiga, valor recuperado, recebimentos por
  empresa e adquirente.
- **Exceções**: fila por tipo, empresa e status. Cada exceção pode ser marcada
  como *Em contestação*, *Resolvida*, *Valor recuperado* ou *Sem ação*, com nota.
  O sistema nunca marca nada como resolvido sozinho, a não ser quando a
  própria reconciliação deixa de encontrar o problema (ex.: o depósito chegou
  depois), e isso fica registrado.
- **Recebimentos**: dia a dia, com os créditos bancários casados.
- **Arquivos**: cada arquivo importado com SHA-256. Reimportar o mesmo arquivo
  ou exportações com períodos sobrepostos não duplica vendas.
- **Auditoria**: toda importação e mudança de status, com botão *Desfazer*.
- **Relatório**: versão para imprimir ou mandar por e-mail.

Para exigir login: `PAYMATCH_USUARIOS="joao:senha1,ana:senha2" python -m paymatch web ...`.
Por padrão o servidor só escuta em `127.0.0.1`.

## Como a conciliação funciona

1. **Auditoria de cada venda**: a taxa cobrada é comparada à taxa contratada
   vigente na data da venda (a regra mais específica vence), e a data prevista
   de pagamento ao prazo contratado, com calendário de dias úteis e feriados
   nacionais.
2. **Recebimentos**: o líquido é somado por adquirente, CNPJ e data de
   pagamento. Os créditos do extrato são identificados pela descrição (STONE,
   CIELO) e pela conta cadastrada da empresa. O casamento é feito em passadas
   determinísticas, da mais estrita para a mais solta:
   1. um crédito com o total do dia, na mesma data;
   2. vários créditos, um por bandeira/produto (a Cielo paga assim);
   3. as mesmas regras aceitando até `dias_busca_deposito` dias úteis de atraso;
   4. o que sobra: as partes que batem são casadas e o resto é comparado ao
      crédito mais próximo, virando *Depósito a menor/maior*;
   5. nada encontrado: *Depósito não encontrado*.

Valores são `Decimal` no motor e centavos inteiros no banco (SQLite). O número
do cartão é guardado só com BIN e final (`516230******1234`).

## Etapas com os arquivos da Stone

Com o **comprovante de pagamento** da Stone, cada depósito é tratado como um
lote identificado (modelo de *payout*):

1. **Vendas → repasses**: a soma do líquido das vendas de cada bandeira e
   modalidade tem de bater com o repasse programado para a data prevista no
   contrato. Só comparamos datas em que todas as vendas que compõem o repasse
   estão nos arquivos importados.
2. **Repasses → banco**: cada repasse tem de cair, pelo valor exato, na conta
   informada pela Stone, na data de pagamento.
3. **Pix da maquininha**: cada venda Pix cai sozinha na conta Stone pelo valor
   bruto, com a tarifa debitada logo em seguida. O PayMatch casa venda a venda e
   confere a tarifa. Sem o relatório de vendas do período, confere a tarifa de
   cada Pix contra a taxa contratada.

Com a **agenda de recebimentos** da Stone (relatório "recebimentos", uma linha
por transação com a data real de pagamento e os cancelamentos descontados), a
etapa 1 deixa de depender do prazo contratado: cada repasse é a soma exata das
transações daquela data, e toda venda aprovada que deveria cair no período e não
está na agenda é apontada.

Arquivos reais validados (out/nov 2026): relatório de vendas e de recebimentos da
Stone (CSV), comprovante de pagamento (o ".xls" do portal, que é um CSV),
extrato da conta Stone (PDF) e extratos do Itaú e do Bradesco (PDF).

A **Cielo** funciona do mesmo jeito: o histórico detalhado de vendas e o
"Recebíveis Detalhado - Lançamentos" do portal (CSV) trazem a data real de
pagamento de cada venda e os descontos, como o aluguel de máquina. O Bradesco
informa no "Dcto." o fim do número do estabelecimento Cielo, o que identifica
créditos com descrição genérica ("VENDA CARTAO DE CREDITO").

Observado nos dados reais: crédito pré-pago é pago em ~D+2 úteis (não D+30);
cancelamentos e transações com falha são pagos e descontados no repasse
seguinte. Use `produto = "credito_prepago"` no cadastro de taxas.

## Layouts suportados

Os importadores procuram o cabeçalho em qualquer linha do arquivo e casam as
colunas por apelidos (`paymatch/importers/stone.py` e `cielo.py`), então
pequenas mudanças de nome de coluna se resolvem acrescentando um apelido.

- **Stone**: relatório de vendas do portal (CSV). Colunas usadas: Stonecode,
  data da venda, bandeira, produto, Stone ID, parcelas, valor bruto, valor
  líquido, desconto de MDR, data de vencimento.
- **Cielo**: relatório de vendas do portal (CSV). Colunas usadas: estabelecimento,
  data da venda, data prevista de pagamento, bandeira, forma de pagamento,
  parcelas, valor bruto, taxas/tarifas, valor líquido, NSU/DOC, autorização, TID.
- **OFX** 1.x (SGML) e 2.x (XML) de qualquer banco; Itaú (341) e Bradesco (237)
  são reconhecidos pelo código.
- **PDF do internet banking PJ** do Itaú ("Lançamentos do período") e do
  Bradesco ("Extrato Mensal / Por Período"). Validado com extratos reais de
  novembro/2026. A leitura é conferida contra os saldos impressos no extrato
  (linha a linha no Bradesco, saldo do dia no Itaú) e contra os totais do
  período; se algo não fechar, o arquivo é recusado com o motivo em vez de
  entrar com erro.
- A origem de cada crédito é reconhecida pela descrição: Stone, Cielo, e também
  Ticket, Alelo, Pluxee, Valecard e VR (cartões frota e benefício, ainda sem
  importador de vendas). No Itaú a Stone informa bandeira e produto
  (`RECEBIMENTO STONE MAST ... DB0587...` = Mastercard débito), e o motor usa
  isso para casar cada crédito com a parte certa das vendas do dia.

## Próximos passos

- Ajustar os importadores aos arquivos reais de Stone, Cielo, Itaú e Bradesco.
- Importar também o arquivo de **pagamentos/recebíveis** das adquirentes e
  montar cada depósito pelos identificadores de pagamento (explica aluguel de
  POS, chargeback e antecipação na hora, em vez de só apontar a diferença).
- EDI Cielo (layout v15) e conciliação Stone via API, para não depender de
  download manual.
- Fitcard.
- Fase 2: cruzamento com as vendas do PDV LBC.
- Hospedagem, usuários com perfis e cadastro de taxas pela tela.

## Desenvolvimento

```bash
pip install pytest
python -m pytest
```

## Versão no navegador (protótipo hospedado)

`navegador/` tem a plataforma rodando 100% no navegador, sem baixar nada de fora: o motor foi
portado para JavaScript (`navegador/js/`: `nucleo.js` = util/calendário/config/motor,
`leitores.js` = importadores, `plataforma.js` = dados e telas). O pacote Python continua sendo a
referência: com os arquivos reais de out/nov/2026 o JS dá exatamente o mesmo resultado (resumo,
179 recebimentos, ocorrências e exceções). Dinheiro em inteiros (milionésimos de real, BigInt
para arredondar meio-par como o `Decimal`). PDFs são lidos com pdf.js 3.11.174
(`navegador/vendor/`, licença Apache 2.0), carregado só quando aparece um PDF.

Os arquivos enviados ficam guardados como anexos (original + registros lidos) e o que é feito na
tela (taxas, empresas, status das exceções, auditoria) fica num banco de documentos.

    python navegador/build.py      # gera navegador/dist/ (index.html, js do motor, pdf.js)

Os módulos JS também rodam no Node (`require("./navegador/js/plataforma.js")`), o que permite
comparar com o Python.
