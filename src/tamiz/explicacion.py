"""Cuenta, con los datos de un archivo concreto, de dónde sale cada una de sus cifras.

No mide nada ni aconseja: enseña los pasos que el análisis dejó guardados. Primero va el cuadro, para
verlas de un vistazo; después, un apartado por cada una, con su resultado, las líneas que lo justifican
y, si hace falta, una tabla. Los dos comparten la clave: así se puede enseñar una sola.

Una cifra del cuadro que reaparece en un apartado lleva el mismo color.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from statistics import median

from tamiz import calidad, grupos
from tamiz.almacen import Almacen, Ficha
from tamiz.calidad import EFICIENCIA_CODEC, Medicion, Nota
from tamiz.comparativa import (
    ESPECIAL,
    FPS_DISTINTOS,
    FPS_EQUIVALENTES,
    PROPIO_MINIMO,
    PROPIO_MINIMO_S,
    VENTAJA_CLARA,
    bitrate_de,
    texto_bitrate,
    texto_mp,
    texto_pct,
)
from tamiz.configuracion import Configuracion
from tamiz.errores import ErrorOperacion
from tamiz.grupos import Grupo
from tamiz.medios import VIDEO

RESPALDOS = 3
BITS_DE_HUELLA = 64
CUADRO = (
    "nota", "resolucion", "detalle", "efectivos", "fps", "bitrate", "duracion", "propio", "limpieza",
    "encuadre",
)
"""El orden del cuadro y de sus explicaciones: antes lo que más resume."""
DE_LA_COMPARACION = {"nota", "limpieza", "encuadre", "propio"}
"""Lo que no significa nada sin otras copias con las que compararse."""
ANCHO_VISIBLE = 2.56
"""Píxeles que ocupa un borde, del 10 al 90 % de su altura, por cada uno de desviación."""
_TINTE = re.compile("\x02(\\w+)\x1f(.*?)\x03", re.DOTALL)

Cifras = Mapping[str, dict]
"""Las de un archivo, por clave. Falta la que no se le midió."""


@dataclass
class Apartado:
    clave: str
    titulo: str
    resultado: str
    lineas: list[str] = field(default_factory=list)
    tabla: list[list[str]] = field(default_factory=list)


def explicar(
    almacen: Almacen, archivo: int, ajustes: Configuracion, fuera: Collection[int] = ()
) -> dict:
    """`fuera` son los que se han apartado con el ojo: no se comparan con los demás."""
    grupo, ficha = next(
        ((g, f) for g in grupos.todos(almacen).values() for f in g.fichas if f.archivo.id == archivo),
        (None, None),
    )
    if grupo is None or ficha is None:
        raise ErrorOperacion("El archivo no está en ningún grupo.")
    del_grupo = {
        p["id"]: {c["clave"]: c for c in p["cifras"]} for p in grupos.trazar(almacen, grupo, fuera)
    }
    contado = contar(almacen, grupo, ficha, ajustes, del_grupo, fuera)
    contado["frente"] = _frente(grupo, fuera)
    contado["avisos"] = _avisos(grupo, ficha, fuera)
    contado["apartados"] += _presentar(_de_donde_sale(almacen, grupo, ficha, del_grupo, fuera))
    return contado


def contar(
    almacen: Almacen, grupo: Grupo, ficha: Ficha, ajustes: Configuracion,
    del_grupo: Mapping[int, Cifras], fuera: Collection[int] = (), sin: Collection[str] = (),
) -> dict:
    """El cuadro y sus explicaciones. `sin` son las cifras que aquí no vienen a cuento."""
    cifras, medido = del_grupo[ficha.archivo.id], bool(ficha.medicion.pixeles)
    explicaciones = {
        "nota": lambda: _nota(grupo, ficha, ajustes, cifras),
        "resolucion": lambda: _resolucion(grupo, ficha, del_grupo, fuera),
        "detalle": lambda: _detalle(almacen, ficha, cifras),
        "efectivos": lambda: _efectivos(ficha, cifras),
        "fps": lambda: _fotogramas(ficha, cifras),
        "bitrate": lambda: _bitrate(ficha, cifras),
        "duracion": lambda: _duracion(ficha, cifras),
        "propio": lambda: _propio(almacen, grupo, ficha, del_grupo, fuera),
        "limpieza": lambda: _limpieza(ficha, ajustes, cifras),
        "encuadre": lambda: _encuadre(ficha, cifras),
    }
    claves = [c for c in CUADRO if c not in sin and (grupo.compite or c not in DE_LA_COMPARACION)]
    # Un análisis antiguo no guardaba el desglose de estas dos, pero algo se puede decir de ellas.
    apartados = [
        explicaciones[c]() for c in claves if c in cifras or (medido and c in ("nota", "limpieza"))
    ]
    return {
        "id": ficha.archivo.id, "ruta": ficha.archivo.ruta, "frente": None, "avisos": [],
        "cuadro": [cifras[c] for c in claves if c in cifras], "apartados": _presentar(apartados),
    }


def rasgos(grupo: Grupo, ficha: Ficha) -> list[dict]:
    """Lo que llama la atención de un archivo y no es una cifra, con la misma forma que ellas."""
    if not grupo.compite:
        return []
    hallados = []
    iguales = _identicas(grupo, ficha)
    if iguales:
        resto = f" y {len(iguales) - 1} más" if len(iguales) > 1 else ""
        hallados.append(("identica", "Copia exacta", f"es idéntica a {iguales[0]}{resto}"))
    if ficha.medicion.alterada:
        hallados.append(("alterada", "Alterada", "está en espejo o con otro color que la mayoría"))
    if ficha.medicion.dudosa:
        hallados.append(("duda", "Por confirmar", "parece una copia, pero no se ha podido comprobar "
                         "superponiendo los fotogramas"))
    return [
        {"clave": clave, "nombre": nombre, "texto": "", "marca": ESPECIAL, "nota": nota, "rango": []}
        for clave, nombre, nota in hallados
    ]


def _identicas(grupo: Grupo, ficha: Ficha) -> list[str]:
    return [f.archivo.ruta for f in grupo.fichas
            if f is not ficha and f.archivo.contenido == ficha.archivo.contenido]


def _de_donde_sale(
    almacen: Almacen, grupo: Grupo, ficha: Ficha, del_grupo: Mapping[int, Cifras], fuera: Collection[int]
) -> list[Apartado]:
    """Lo que no explica ninguna cifra: sus rasgos, de qué se recortó y dónde más está."""
    apartados = []
    for rasgo in rasgos(grupo, ficha):
        clave, lineas = rasgo["clave"], [f"{rasgo['nota'].capitalize()}."]
        if clave == "identica":
            lineas = ["Tienen los mismos bytes, así que todas sus medidas son iguales: "
                      f"{', '.join(_identicas(grupo, ficha))}."]
        elif clave == "duda":
            lineas.append("Las huellas se parecen, pero al poner un fotograma sobre otro no encajan lo "
                          "bastante. Puede ser otra toma o llevar mucho encima: míralo tú.")
        elif clave == "alterada":
            lineas.append("Resta en la nota, donde aparece como una fila aparte.")
        apartados.append(Apartado(clave, rasgo["nombre"], "", lineas))
    if ficha.motivo and not ficha.motivo.startswith("copia exacta de "):
        apartados.append(Apartado("procedencia", "Procedencia", "", [
            f"{ficha.motivo[0].upper()}{ficha.motivo[1:]}."]))
    if ficha.falta is not None:
        apartados.append(Apartado(
            "cobertura", "En otros archivos", f"faltan {ficha.falta:.1f} s" if ficha.falta else "entero",
            ["Es lo que muestra este compilado y no está, por separado, en ningún otro archivo."
             if ficha.falta else "Todo lo que muestra está, por separado, en otros archivos."],
        ))
    if ficha.archivo.tipo != VIDEO and grupo.compite:
        tabla = _respaldos(almacen, grupo, ficha, del_grupo, fuera)
        if tabla:
            apartados.append(Apartado("copias", "En otras copias", "", [], tabla))
    return apartados


def _frente(grupo: Grupo, fuera: Collection[int]) -> str | None:
    """Con quién se compara, o None si aquí no se compara nada."""
    if not grupo.compite:
        return None
    quedan = sum(f.archivo.id not in fuera for f in grupo.fichas)
    if quedan == len(grupo.fichas) or grupo.desactualizado:
        return "Frente al grupo"
    return "Frente al único visible" if quedan == 1 else f"Frente a los {quedan} visibles"


def _presentar(apartados: list[Apartado]) -> list[dict]:
    return [
        {
            "clave": a.clave, "titulo": a.titulo, "resultado": _trocear(a.resultado),
            "lineas": [_trocear(x) for x in a.lineas],
            "tabla": [[_trocear(x) for x in fila] for fila in a.tabla],
        }
        for a in apartados
    ]


def _tinte(texto: str, cifras: Cifras, clave: str) -> str:
    """El texto con el color que tiene esa cifra en el cuadro."""
    marca = cifras.get(clave, {}).get("marca")
    return f"\x02{marca}\x1f{texto}\x03" if marca else texto


def _tinte_si_es(texto: str, cifras: Cifras, clave: str) -> str:
    """Solo si es la misma cifra: un paso intermedio puede coincidir con ella o no."""
    return _tinte(texto, cifras, clave) if texto == cifras.get(clave, {}).get("texto") else texto


def _trocear(texto: str) -> list[list[str | None]]:
    """Trozos de texto con su color, o None."""
    partes = _TINTE.split(texto)
    trozos: list[list[str | None]] = [[partes[0], None]]
    for marca, tenido, liso in zip(partes[1::3], partes[2::3], partes[3::3], strict=True):
        trozos += [[tenido, marca], [liso, None]]
    return [t for t in trozos if t[0]]


def _avisos(grupo: Grupo, ficha: Ficha, fuera: Collection[int]) -> list[str]:
    avisos = []
    if grupo.de_compilados:
        avisos.append("Está en Compilados: lo que cuenta es qué partes suyas están en otros archivos.")
    elif not grupo.compite:
        avisos.append("En este grupo no se compara nada: son sus propias medidas.")
    elif ficha.archivo.id in fuera and not grupo.desactualizado:
        avisos.append("Está opaco u oculto, así que no entra en la comparación. Con el ojo vuelve.")
    if not ficha.medicion.pixeles:
        avisos.append("Solo se miden los archivos que tienen copias, y este no las tenía al analizar.")
    elif ficha.medicion.prueba is None:
        avisos.append("Se analizó con una versión anterior, que no guardaba todos los pasos. "
                      "Vuelve a ejecutar «tamiz analizar» para verlos.")
    if grupo.desactualizado:
        avisos.append("El grupo está desactualizado: lo que depende de los demás archivos es de antes "
                      "del último cambio. Se rehace con «Cifras y pistas», en el circuito (↻).")
    return avisos


def _fino(x: float) -> str:
    return f"{100 * x:.1f} %"


def _medidas(ficha: Ficha) -> str:
    return f"{ficha.archivo.metadatos.ancho}×{ficha.archivo.metadatos.alto}"


def _equivalente(ficha: Ficha) -> str:
    m = ficha.archivo.metadatos
    lado = (ficha.medicion.pixeles_efectivos / max(1, m.ancho * m.alto)) ** 0.5
    return f"{m.ancho * lado:.0f}×{m.alto * lado:.0f}"


def _zona_util(ficha: Ficha) -> float:
    m, propia = ficha.archivo.metadatos, ficha.medicion
    # Los análisis anteriores no la guardaban, pero va incluida en los píxeles.
    return propia.util if propia.util is not None else min(1.0, propia.pixeles / (m.ancho * m.alto))


def _conclusion(cifras: Cifras, clave: str) -> list[str]:
    """La misma nota que se lee al pasar el ratón por la cifra."""
    if clave not in cifras or not cifras[clave]["rango"]:
        return []  # No hay con qué compararla.
    if not cifras[clave]["marca"]:
        return ["No destaca: ni es la mayor ni la menor de las que se comparan, o todas son iguales."]
    nota = cifras[clave]["nota"].replace("engaña: ", "engaña, porque ")
    return [f"{_tinte('Conclusión:', cifras, clave)} {nota}."]


def _propio(
    almacen: Almacen, grupo: Grupo, ficha: Ficha, del_grupo: Mapping[int, Cifras], fuera: Collection[int]
) -> Apartado:
    cifras = del_grupo[ficha.archivo.id]
    duracion = ficha.archivo.metadatos.duracion
    return Apartado("propio", "Contenido propio", _tinte(cifras["propio"]["texto"], cifras, "propio"), [
        f"De sus {duracion:.1f} s, los que no aparecen en ningún otro video de los que se comparan. "
        f"Menos de {PROPIO_MINIMO_S:g} s o del {texto_pct(PROPIO_MINIMO)} de lo que dura no cuenta: es "
        "lo que yerran las huellas.",
        *_conclusion(cifras, "propio"),
    ], _respaldos(almacen, grupo, ficha, del_grupo, fuera))


def _respaldos(
    almacen: Almacen, grupo: Grupo, ficha: Ficha, del_grupo: Mapping[int, Cifras], fuera: Collection[int]
) -> list[list[str]]:
    """Las del grupo que más tienen de él."""
    propio = ficha.archivo.id
    otras = {f.archivo.id: f for f in grupo.fichas if f is not ficha and f.archivo.id not in fuera}
    filas = []
    for x in almacen.relaciones(propio):
        otra = otras.get(x.b if x.a == propio else x.a)
        if otra:
            filas.append((x.cobertura_a if x.a == propio else x.cobertura_b, x.distancia, otra))
    filas.sort(key=lambda x: (-x[0], x[1]))
    encuadre = max(ficha.medicion.encuadre, 0.05)
    tabla = [
        [f.archivo.ruta, texto_pct(cubre), texto_pct(f.medicion.encuadre / encuadre),
         _tinte(f"{f.medicion.puntaje:.2f}", del_grupo.get(f.archivo.id, {}), "nota")
         if f.medicion.pixeles else "–",
         f"{distancia:.1f} de {BITS_DE_HUELLA}"]
        for cubre, distancia, f in filas[:RESPALDOS]
    ]
    return [["Copia", "Tiene de esta", "Encuadre", "Nota", "Bits distintos"], *tabla] if tabla else []


def _desglose(grupo: Grupo, ficha: Ficha, ajustes: Configuracion) -> Nota | None:
    m = ficha.medicion
    if m.nota or grupo.desactualizado:
        return m.nota
    # Un análisis anterior no la guardaba: se rehace, y solo vale si da lo mismo.
    medidas: list[Medicion] = [f.medicion for f in grupo.fichas if f.medicion.pixeles]
    nota = calidad.desglosar(medidas, ajustes.calidad)[next(i for i, x in enumerate(medidas) if x is m)]
    return nota if abs(nota.total - _penalizacion(m) - m.puntaje) < 0.005 else None


def _penalizacion(m: Medicion) -> float:
    return calidad.PENALIZACION_ALTERADA * m.alterada


def _nota(grupo: Grupo, ficha: Ficha, ajustes: Configuracion, cifras: Cifras) -> Apartado:
    m = ficha.medicion
    apartado = Apartado("nota", "Nota", f"{_tinte(f'{m.puntaje:.2f}', cifras, 'nota')} de 1")
    n = _desglose(grupo, ficha, ajustes)
    if n is None:
        apartado.lineas.append("No quedó guardado con qué copias se comparó.")
        return apartado
    nominal = calidad.PESO_NOMINAL
    densidad = _tinte_si_es(texto_mp(n.densidad), cifras, "efectivos")
    limpieza = _tinte(f"{n.limpieza:.2f}", cifras, "limpieza")
    cuentas = [
        ("Detalle", f"{1 - nominal:.2f} × √({densidad} / {texto_mp(n.mejor_densidad)}) + "
                    f"{nominal:.2f} × √({texto_mp(n.nominal)} / {texto_mp(n.mejor_nominal)})",
         n.detalle),
        ("Limpieza", "lleva fondo de relleno" if m.relleno else "ver «Limpieza»", n.limpieza),
        ("Fluidez", f"{m.fps:.1f} / {n.tope_fps:.1f} fps distintos, como mucho 1"
         if n.tope_fps else "no se aplica a imágenes", n.fluidez),
    ]
    apartado.lineas.append(
        "Suma ponderada de tres valores de 0 a 1. En el detalle, cada archivo se divide entre el "
        "mejor del grupo: primero en píxeles efectivos y luego en declarados."
    )
    if abs(m.encuadre - 1) >= 0.005:
        apartado.lineas.append(
            f"Esos píxeles van divididos entre la parte de la escena que muestra "
            f"({_tinte(texto_pct(m.encuadre), cifras, 'encuadre')}), "
            "para que un recorte no gane por ir ampliado."
        )
    apartado.tabla = [["Parte", "Cuenta", "Valor", "Porcentaje", "Suma"]] + [
        [parte, cuenta, limpieza if parte == "Limpieza" else f"{valor:.2f}", texto_pct(peso),
         f"{valor * peso:.3f}"]
        for (parte, cuenta, valor), peso in zip(cuentas, n.pesos, strict=True)
    ]
    if m.alterada:
        apartado.tabla.append(
            ["Alterada", "en espejo o con otro color que la mayoría", "", "", f"−{_penalizacion(m):.3f}"]
        )
    apartado.tabla.append(["Total", "", "", "", _tinte(f"{m.puntaje:.3f}", cifras, "nota")])
    apartado.lineas += _conclusion(cifras, "nota")
    return apartado


def _detalle(almacen: Almacen, ficha: Ficha, cifras: Cifras) -> Apartado:
    m = ficha.medicion
    detalle = _tinte(texto_pct(m.detalle), cifras, "detalle")
    medido = median(m.detalles) if m.detalles else m.detalle / m.ajuste
    sin_ajustar = _tinte_si_es(texto_pct(medido), cifras, "detalle")
    apartado = Apartado("detalle", "Detalle real", f"{detalle} por lado", [
        "Se mira cuántos píxeles ocupan los bordes más marcados al pasar de un lado a otro: un 540p "
        "ampliado a 1080p declara el doble por lado, pero sus bordes ocupan el doble. Ni el grano ni "
        "los rótulos cuentan como detalle.",
    ])
    if m.prueba:
        medidas = ", ".join(map(texto_pct, m.detalles))
        apartado.lineas.append(
            f"Medido en {len(m.detalles)} fotogramas: {medidas}. Mediana: {sin_ajustar}."
            if len(m.detalles) > 1 else f"Medido en este archivo: {sin_ajustar}."
        )
        apartado.lineas.append(_bordes(m, cifras))
        if abs(m.ajuste - 1) >= 0.005:
            referencia = almacen.archivo(m.referencia) if m.referencia else None
            apartado.lineas.append(
                "Unas escenas tienen más detalle que otras. Se corrige con la referencia del grupo"
                f"{f' ({referencia.ruta})' if referencia else ''}, medida en las mismas: "
                f"{sin_ajustar} × {m.ajuste:.2f} = {detalle}"
                f"{', que es el máximo' if medido * m.ajuste > 1.005 else ''}."
            )
    apartado.lineas += _conclusion(cifras, "detalle")
    return apartado


def _efectivos(ficha: Ficha, cifras: Cifras) -> Apartado:
    m, util = ficha.medicion, _zona_util(ficha)
    contenido = m.pixeles / max(1.0, ficha.archivo.metadatos.ancho * ficha.archivo.metadatos.alto * util)
    efectivos = _tinte(texto_mp(m.pixeles_efectivos), cifras, "efectivos")
    return Apartado("efectivos", "Píxeles efectivos", efectivos, [
        "Los que harían falta para guardar el mismo detalle sin ampliar nada: "
        f"{_tinte(_medidas(ficha), cifras, 'resolucion')} × "
        f"({_tinte(texto_pct(m.detalle), cifras, 'detalle')})²"
        + (f" × {util:.2f} sin bandas" if util < 0.995 else "")
        + (f" × {contenido:.2f} sin el fondo de relleno" if contenido < 0.995 else "")
        + f" = {efectivos}, como un {_equivalente(ficha)} auténtico.",
        *_conclusion(cifras, "efectivos"),
    ])


def _bordes(m: Medicion, cifras: Cifras) -> str:
    p = m.prueba
    if not p or p.borde is None:
        return "No tiene bordes marcados que medir: se da por bueno al 100 %."
    ocupan, nitido = (ANCHO_VISIBLE * max(x, calidad.BORDE_NITIDO) for x in (p.borde, 0.0))
    cual = "En el más cercano a la mediana" if len(m.detalles) > 1 else "En esa medida"
    return (f"{cual}, ocupan {ocupan:.1f} píxeles; sin ninguna pérdida serían {nitido:.1f}: "
            f"{nitido:.1f} / {ocupan:.1f} = {_tinte_si_es(texto_pct(p.escala), cifras, 'detalle')}.")


def _resolucion(
    grupo: Grupo, ficha: Ficha, del_grupo: Mapping[int, Cifras], fuera: Collection[int]
) -> Apartado:
    m, meta, cifras = ficha.medicion, ficha.archivo.metadatos, del_grupo[ficha.archivo.id]
    declara = _tinte(texto_mp(meta.ancho * meta.alto), cifras, "resolucion")
    apartado = Apartado("resolucion", "Resolución", _tinte(_medidas(ficha), cifras, "resolucion"))
    if not m.pixeles:
        apartado.lineas = [f"Declara {declara}.", *_conclusion(cifras, "resolucion")]
        return apartado
    efectivos = _tinte(texto_mp(m.pixeles_efectivos), cifras, "efectivos")
    apartado.lineas.append(f"Declara {declara} y muestra {efectivos} efectivos.")
    if not grupo.compite:
        return apartado
    otras = [f for f in grupo.fichas
             if f is not ficha and f.medicion.pixeles and f.archivo.id not in fuera]
    mejor = max(otras, key=lambda f: f.medicion.pixeles_efectivos, default=None)
    if mejor:
        suyas = del_grupo[mejor.archivo.id]
        veces = mejor.medicion.pixeles_efectivos / max(1.0, m.pixeles_efectivos)
        apartado.lineas.append(
            f"De las demás, la de más detalle es {mejor.archivo.ruta}: "
            f"{_tinte(_medidas(mejor), suyas, 'resolucion')} con "
            f"{_tinte(texto_mp(mejor.medicion.pixeles_efectivos), suyas, 'efectivos')} efectivos, "
            f"{veces:.2f} veces los de esta."
        )
    apartado.lineas.append(
        "Una resolución engaña si otra copia más pequeña tiene más de "
        f"{VENTAJA_CLARA} veces sus píxeles efectivos."
    )
    apartado.lineas += _conclusion(cifras, "resolucion")
    return apartado


def _fotogramas(ficha: Ficha, cifras: Cifras) -> Apartado:
    declarados, reales = ficha.archivo.metadatos.fps, ficha.medicion.fps
    if not reales:
        return Apartado("fps", "Fotogramas", _tinte(cifras["fps"]["texto"], cifras, "fps"), [
            "Son los que declara: no se ha medido cuántos son distintos.", *_conclusion(cifras, "fps"),
        ])
    parte = reales / declarados if declarados else 1.0
    distintos = _tinte(f"{reales:.1f}", cifras, "fps")
    return Apartado("fps", "Fotogramas", f"{distintos} distintos por segundo", [
        "En los 2.5 segundos centrales se quitan los fotogramas casi iguales al anterior y se cuentan "
        f"los que quedan: {distintos} por segundo de {_tinte(f'{declarados:.2f}', cifras, 'fps')} "
        f"declarados, el {_tinte(texto_pct(parte), cifras, 'fps')}.",
        f"Engaña si baja del {texto_pct(FPS_DISTINTOS)} y otra copia que declara menos fps muestra "
        f"al menos el {texto_pct(FPS_EQUIVALENTES)} de sus fotogramas distintos.",
        *_conclusion(cifras, "fps"),
    ])


def _bitrate(ficha: Ficha, cifras: Cifras) -> Apartado:
    codec, bitrate = ficha.archivo.metadatos.codec, bitrate_de(ficha)
    eficiencia = EFICIENCIA_CODEC.get(codec, 1.0)
    return Apartado("bitrate", "Bitrate", _tinte(texto_bitrate(bitrate), cifras, "bitrate"), [
        "Solo informa: no cuenta en la nota.",
        f"El códec {codec} cuenta ×{eficiencia:g} respecto a h264: "
        f"rinde como {texto_bitrate(bitrate * eficiencia)}.",
        f"Engaña si otra copia con menos bitrate tiene más de {VENTAJA_CLARA} veces su "
        "detalle real, o rinde esas veces más por usar un códec mejor.",
        *_conclusion(cifras, "bitrate"),
    ])


def _de_grano(m: Medicion, grano: float, parte: float) -> str:
    if m.ruido is None:
        return "Grano: no se ha podido comparar con el de otras copias."
    limites = (f"Por debajo de {calidad.GRANO_INVISIBLE:g} no se nota y desde {calidad.GRANO_MAXIMO:g} "
               "ya no puede empeorar")
    return (f"Grano: sus zonas lisas varían {grano:.1f} niveles de gris más que las de copias igual de "
            f"definidas. {limites}: resta el {_fino(parte)}.")


def _limpieza(ficha: Ficha, ajustes: Configuracion, cifras: Cifras) -> Apartado:
    m, tope = ficha.medicion, ajustes.calidad.superposicion_maxima
    bandas = 1 - _zona_util(ficha)
    rotulos = max(0.0, m.superposicion - calidad.PENALIZACION_BANDAS * bandas)
    grano = m.nota.grano if m.nota else 0.0
    por_grano = calidad.parte_de_grano(grano)
    limpieza = 0.0 if m.relleno else (1 - min(1.0, m.superposicion / tope)) * (1 - por_grano)
    limpia = _tinte(texto_pct(limpieza), cifras, "limpieza")
    apartado = Apartado("limpieza", "Limpieza", limpia, [
        f"Rótulos o marcas que otras copias no llevan: {_fino(rotulos)} de la imagen.",
        f"Bandas alrededor: {_fino(bandas)} de la imagen, que cuenta la décima parte.",
        _de_grano(m, grano, por_grano),
    ])
    if m.relleno:
        apartado.lineas.append("Rellena el marco con un fondo borroso o fijo: "
                               f"la limpieza queda en el {limpia}.")
    else:
        apartado.lineas.append(
            f"(1 − {_fino(m.superposicion)} / {_fino(tope)}) × (1 − {_fino(por_grano)}) = {limpia}, "
            "con mínimo 0."
        )
    apartado.lineas += _conclusion(cifras, "limpieza")
    return apartado


def _encuadre(ficha: Ficha, cifras: Cifras) -> Apartado:
    encuadre = _tinte(texto_pct(ficha.medicion.encuadre), cifras, "encuadre")
    return Apartado("encuadre", "Encuadre", encuadre, [
        f"Muestra el {encuadre} de la escena que se ve en la referencia del grupo. Más del 100 % es que "
        "enseña algo que a ella le falta.",
        *_conclusion(cifras, "encuadre"),
    ])


def _duracion(ficha: Ficha, cifras: Cifras) -> Apartado:
    duracion = _tinte(f"{ficha.archivo.metadatos.duracion:.1f} s", cifras, "duracion")
    return Apartado("duracion", "Duración", duracion, [
        "Es lo que declara el archivo. Engaña si va más lento o más rápido que los demás: dura distinto "
        "sin mostrar más ni menos.",
        *_conclusion(cifras, "duracion"),
    ])
