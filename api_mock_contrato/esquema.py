"""Validador de um subconjunto de JSON Schema, escrito em biblioteca padrão.

O ponto do módulo é a divergência carregar o CAMINHO do campo (``corpo.itens[1].sku``).
Uma mensagem "payload inválido" não conserta nada às 3h da manhã.

Tipos aceitos (nomes em português, para o contrato ser legível na revisão):
``objeto``, ``lista``, ``texto``, ``inteiro``, ``decimal``, ``booleano``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

TIPOS_VALIDOS = {"objeto", "lista", "texto", "inteiro", "decimal", "booleano"}

FORMATOS = {
    "data-hora": re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"),
    "data": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "email": re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$"),
}


@dataclass(frozen=True)
class Divergencia:
    """Uma diferença entre o que o contrato promete e o que o dado é."""

    caminho: str
    codigo: str
    detalhe: str

    def __str__(self) -> str:
        return f"{self.caminho}: {self.detalhe}"


def tipo_de(valor) -> str:
    """Nome do tipo do contrato para um valor Python (bool antes de int, de propósito)."""
    if valor is None:
        return "nulo"
    if isinstance(valor, bool):
        return "booleano"
    if isinstance(valor, int):
        return "inteiro"
    if isinstance(valor, float):
        return "decimal"
    if isinstance(valor, str):
        return "texto"
    if isinstance(valor, list):
        return "lista"
    if isinstance(valor, dict):
        return "objeto"
    return type(valor).__name__


def resolver(schema: dict, componentes: dict) -> dict:
    """Resolve ``{"$ref": "Pedido"}`` para o schema do componente."""
    visto = set()
    while "$ref" in schema:
        nome = schema["$ref"]
        if nome in visto:
            raise ValueError(f"referência circular em ${nome}")
        visto.add(nome)
        if nome not in componentes:
            raise ValueError(f"componente não declarado: {nome}")
        schema = componentes[nome]
    return schema


def validar(valor, schema: dict, componentes: dict, caminho: str = "corpo") -> list:
    """Valida ``valor`` contra ``schema`` e devolve a lista de divergências."""
    schema = resolver(schema, componentes)
    div: list = []

    if valor is None:
        if not schema.get("nulo_permitido", False):
            div.append(Divergencia(caminho, "nulo", "não pode ser nulo"))
        return div

    esperado = schema["tipo"]
    obtido = tipo_de(valor)
    if esperado == "decimal" and obtido == "inteiro":
        obtido = "decimal"  # inteiro serve de decimal; o contrário não
    if obtido != esperado:
        div.append(Divergencia(
            caminho, "tipo", f"esperado {esperado}, veio {tipo_de(valor)}"))
        return div

    if esperado == "objeto":
        div.extend(_validar_objeto(valor, schema, componentes, caminho))
    elif esperado == "lista":
        div.extend(_validar_lista(valor, schema, componentes, caminho))
    elif esperado == "texto":
        div.extend(_validar_texto(valor, schema, caminho))
    else:
        div.extend(_validar_numero(valor, schema, caminho))

    if "enum" in schema and valor not in schema["enum"]:
        div.append(Divergencia(
            caminho, "enum",
            f"valor {valor!r} fora do enum {schema['enum']}"))
    return div


def _validar_objeto(valor, schema, componentes, caminho) -> list:
    div = []
    props = schema.get("propriedades", {})
    for nome in schema.get("obrigatorios", []):
        if nome not in valor:
            div.append(Divergencia(
                f"{caminho}.{nome}", "obrigatorio", "campo obrigatório ausente"))
    if not schema.get("adicionais", False):
        for nome in valor:
            if nome not in props:
                div.append(Divergencia(
                    f"{caminho}.{nome}", "nao_declarado",
                    "campo não declarado no contrato"))
    for nome, sub in props.items():
        if nome in valor:
            div.extend(validar(valor[nome], sub, componentes, f"{caminho}.{nome}"))
    return div


def _validar_lista(valor, schema, componentes, caminho) -> list:
    div = []
    minimo = schema.get("min_itens")
    maximo = schema.get("max_itens")
    if minimo is not None and len(valor) < minimo:
        div.append(Divergencia(
            caminho, "tamanho", f"lista com {len(valor)} itens, mínimo {minimo}"))
    if maximo is not None and len(valor) > maximo:
        div.append(Divergencia(
            caminho, "tamanho", f"lista com {len(valor)} itens, máximo {maximo}"))
    itens = schema.get("itens")
    if itens is not None:
        for i, item in enumerate(valor):
            div.extend(validar(item, itens, componentes, f"{caminho}[{i}]"))
    return div


def _validar_texto(valor, schema, caminho) -> list:
    div = []
    if "min_tam" in schema and len(valor) < schema["min_tam"]:
        div.append(Divergencia(
            caminho, "tamanho",
            f"texto com {len(valor)} caracteres, mínimo {schema['min_tam']}"))
    if "max_tam" in schema and len(valor) > schema["max_tam"]:
        div.append(Divergencia(
            caminho, "tamanho",
            f"texto com {len(valor)} caracteres, máximo {schema['max_tam']}"))
    if "padrao" in schema and not re.match(schema["padrao"], valor):
        div.append(Divergencia(
            caminho, "padrao", f"{valor!r} não casa com {schema['padrao']}"))
    formato = schema.get("formato")
    if formato:
        if formato not in FORMATOS:
            raise ValueError(f"formato desconhecido no contrato: {formato}")
        if not FORMATOS[formato].match(valor):
            div.append(Divergencia(
                caminho, "formato", f"{valor!r} não é {formato} válido"))
    return div


def _validar_numero(valor, schema, caminho) -> list:
    div = []
    if "minimo" in schema and valor < schema["minimo"]:
        div.append(Divergencia(
            caminho, "faixa", f"{valor} abaixo do mínimo {schema['minimo']}"))
    if "maximo" in schema and valor > schema["maximo"]:
        div.append(Divergencia(
            caminho, "faixa", f"{valor} acima do máximo {schema['maximo']}"))
    if "multiplo_de" in schema:
        passo = schema["multiplo_de"]
        if round(valor / passo) * passo != round(valor, 10):
            div.append(Divergencia(
                caminho, "faixa", f"{valor} não é múltiplo de {passo}"))
    return div


def converter_texto(bruto: str, schema: dict):
    """Converte um parâmetro que chegou como texto (query/path) para o tipo do contrato.

    Devolve ``(valor, erro_ou_None)``. Query string não tem tipo: quem tipa é o contrato.
    """
    tipo = schema.get("tipo", "texto")
    if tipo == "texto":
        return bruto, None
    if tipo == "inteiro":
        try:
            return int(bruto), None
        except ValueError:
            return bruto, f"{bruto!r} não é inteiro"
    if tipo == "decimal":
        try:
            return float(bruto), None
        except ValueError:
            return bruto, f"{bruto!r} não é decimal"
    if tipo == "booleano":
        if bruto in ("true", "1"):
            return True, None
        if bruto in ("false", "0"):
            return False, None
        return bruto, f"{bruto!r} não é booleano"
    return bruto, f"tipo {tipo} não é aceito em parâmetro"
