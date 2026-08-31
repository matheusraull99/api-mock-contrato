"""api-mock-contrato — mock de API gerado do contrato, e não escrito à mão.

Módulos:

* ``contrato``    — lê e checa o contrato declarado (subconjunto de OpenAPI em JSON);
* ``esquema``     — validador de schema com caminho do campo em cada divergência;
* ``exemplos``    — geração determinística de exemplos a partir do schema;
* ``servidor``    — o mock HTTP gerado do contrato (biblioteca padrão);
* ``caos``        — modo caos declarado: latência, 500, 429, truncada, campo faltando;
* ``cliente``     — robô-cliente de exemplo, para o mock ter o que exercitar;
* ``verificacao`` — conformidade nos dois sentidos (ida e volta);
* ``deriva``      — o fornecedor mudou e não avisou;
* ``gravacao``    — gravar e reproduzir, para o teste não depender de rede.
"""

__version__ = "1.0.0"
