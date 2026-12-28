/* Panel izquierdo: la lista de grupos, con su buscador, su filtro y su orden. En lugar de la lista puede
   estar la de los que más se parecen a un archivo, hasta que se cierre.

   Arriba, sin moverse al recorrer la lista, van los fijados y el recién creado mientras se le pone
   nombre. Después, las cajas y las salas, que siempre están, y los grupos en el orden elegido. De los bloques de las
   carpetas, de elegir varios y de arrastrarlos se ocupa `jerarquia`. */

import { buscarGrupos, MAXIMO } from "./buscador.js";
import { $, contar, crear, dibujar, intentar, mb, pedir, TIPOS } from "./comun.js";
import { abrirEnPanel, conBloques, cuantosDentro, iniciarJerarquia, lugarDe, movible, pintarElegidos,
  recibirGrupos, reunir, tieneFila } from "./jerarquia.js";

const ORDENES = {
  numero: (a, b) => a.grupo - b.grupo,
  nuevos: (a, b) => b.grupo - a.grupo,
  nombre: (a, b) => a.nombre.localeCompare(b.nombre, "es", { numeric: true, sensitivity: "base" }),
  archivos: (a, b) => b.archivos - a.archivos,
  octetos: (a, b) => b.octetos - a.octetos,
  // Los que no tienen sitio empatan, y entonces decide el número.
  manual: (a, b) => lugarDe(a) - lugarDe(b),
};
const CLAVE_DEL_ORDEN = "tamiz.orden";
/* El que sale en el desplegable mientras la lista no sigue ninguno de los suyos: buscando, o por parecido.
   Así, elegir cualquiera, aunque sea el que había, es un cambio y devuelve la lista a él. */
const NINGUNO = "ninguno";

let grupos = [];
let abierto = null;
/* El elegido por quien usa la lista. */
let orden = "numero";
/* El grupo que espera nombre: { grupo, entrada }. La entrada es siempre la misma, para que lo
   escrito sobreviva a los cambios de la lista. */
let naciente = null;
/* { archivo, criterio, grupos }: a qué se parecen los grupos y según qué. Los da el servidor en orden:
   { grupo, parecido, archivo }, con el archivo de ese grupo por el que se parece. */
let parecidos = null;
let acciones = {};

/* `abrir(numero, mantener)` enseña un grupo; `elegir(numero, ruta)`, porque alguien lo pulsó,
   quizá buscando ese archivo; `alCambiar()` se llama con cada cambio de la lista y `alCargar()`, solo
   cuando la manda el servidor. */
export function iniciarPanel(suyas) {
  acciones = suyas;
}

export const existe = (numero) => grupos.some((g) => g.grupo === numero);

export const nombreDe = (numero) => grupos.find((g) => g.grupo === numero)?.nombre ?? `Grupo ${numero}`;

export function marcarAbierto(numero) {
  abierto = numero;
  for (const nodo of document.querySelectorAll("nav [data-destino]")) {
    const activo = Number(nodo.dataset.destino) === abierto;
    (nodo.querySelector(".abrir") ?? nodo).ariaCurrent = String(activo);
    nodo.dataset.abierto = activo ? "si" : "";
  }
  abrirEnPanel(numero);
}

export async function cargarLista() {
  const [lista, { aplicadas, fallidos }] = await Promise.all([pedir("/api/grupos"), pedir("/api/disco")]);
  grupos = lista;
  recibirGrupos(grupos);
  pintarInterruptor(aplicadas, fallidos);
  pintarLista();
  acciones.alCargar();
}

export const enDisco = () => $("disco").ariaChecked === "true";

function pintarInterruptor(aplicadas, fallidos) {
  $("disco").ariaChecked = String(aplicadas);
  $("disco").classList.toggle("con-fallos", fallidos.length > 0);
  $("disco").title = fallidos.length
    ? `No se ha podido mover ${fallidos.length === 1 ? "1 archivo" : `${fallidos.length} archivos`}. Se volverá a intentar con el próximo cambio.\n${fallidos.slice(0, 5).join("\n")}`
    : aplicadas ? "Las carpetas están también en el disco, y cada cambio las actualiza. Pulsa para devolver los archivos al sitio donde estaban"
    : "Las carpetas solo existen en Tamiz. Pulsa para crearlas también en el dataset, con los archivos de sus grupos dentro";
}

export function ensenar(numero) {
  const nodo = document.querySelector(`nav .grupo[data-destino="${numero}"]`)
    ?? document.querySelector(`nav [data-destino="${numero}"]`);
  nodo?.scrollIntoView({ block: "nearest" });
}

/* A dónde puede ir un clip, en el orden en que se ven: { titulo, sitios }. */
export function destinosDeVideo() {
  const todos = enFila(repartir("", () => true)).filter((g) => g.admite !== "imagen");
  return [["caja", "Cajas"], ["sala", "Salas"], ["grupo", "Grupos"]].map(
    ([clase, titulo]) => ({ titulo, sitios: todos.filter((g) => g.clase === clase) }),
  ).filter(({ sitios }) => sitios.length);
}

function ordenados() {
  return [...grupos].sort((a, b) => ORDENES[orden](a, b) || a.grupo - b.grupo);
}

/* Lo fijado se ve con cualquier filtro. Uno vacío aún no es de ningún tipo: también. */
function repartir(filtro = $("filtro").value, visible = tieneFila) {
  const visibles = ordenados().filter(visible);
  const resto = visibles.filter((g) => !g.fijado && g.grupo !== naciente?.grupo
    && (!filtro || !g.tipo || (g.admite || g.tipo) === filtro));
  return {
    fijados: visibles.filter((g) => g.fijado && g.grupo !== naciente?.grupo),
    // El orden elegido es para los grupos: las cajas y las salas siempre están en el mismo sitio.
    cajas: resto.filter((g) => g.clase === "caja").sort((a, b) => b.grupo - a.grupo),
    salas: resto.filter((g) => g.clase === "sala").sort((a, b) => b.grupo - a.grupo),
    demas: resto.filter((g) => g.clase === "grupo"),
  };
}

const enFila = ({ fijados, cajas, salas, demas }) => [...fijados, ...cajas, ...salas, ...demas];

function pintarLista() {
  const resultados = buscarGrupos(grupos, $("buscar").value);
  const buscando = Boolean($("buscar").value.trim());
  // El archivo ya no está: no hay a qué parecerse.
  if (parecidos && !grupoDe(parecidos.archivo.id)) parecidos = null;
  $("resultados").hidden = !buscando && !parecidos;
  $("fijados").hidden = $("lista").hidden = !$("resultados").hidden;
  pintarTotales();
  $("sin-orden").textContent = buscando ? "Por coincidencia" : "Por parecido";
  $("orden").value = buscando || parecidos ? NINGUNO : orden;
  // Nunca las dos a la vez: cada grupo está en la página una sola vez.
  if (buscando) pintarResultados(resultados);
  else if (parecidos) pintarParecidos();
  else pintarGrupos();
  marcarAbierto(abierto);
  pintarElegidos();
  acciones.alCambiar();
}

function pintarTotales() {
  const todos = enFila(repartir());
  const cuantos = todos.filter((g) => g.clase === "grupo").length;
  const total = todos.reduce((suma, g) => suma + g.octetos, 0);
  $("totales").textContent = `${cuantos} ${cuantos === 1 ? "grupo" : "grupos"} · ${mb(total)}`;
}

function pintarResultados(resultados) {
  $("fijados").replaceChildren();
  $("lista").replaceChildren();
  const cuantos = resultados.length;
  const texto = !cuantos ? "Ningún grupo ni archivo se parece a eso"
    : cuantos === 1 ? "1 grupo encontrado"
    : cuantos === MAXIMO ? `Los ${MAXIMO} que más se parecen` : `${cuantos} grupos encontrados`;
  $("resultados").replaceChildren(rotulo(texto),
    ...conBloques(resultados.map(({ grupo, archivo }) => ({ g: grupo, nodo: entrada(grupo, archivo) }))));
}

/* Los grupos por lo que se parecen a un archivo */

const grupoDe = (id) => grupos.find((g) => g.ids.includes(id));

export const criterioPuesto = (id) => (parecidos?.archivo.id === id ? parecidos.criterio.clave : null);

export function mostrarParecidos(nuevos) {
  parecidos = nuevos;
  $("buscar").value = "";
  pintarLista();
  $("resultados").scrollTop = 0;
}

function cerrarParecidos() {
  parecidos = null;
  pintarLista();
  ensenar(abierto);
}

/* Los grupos se pintan como están ahora; el orden es el que tenían cuando se pidió. */
function pintarParecidos() {
  const escribiendo = naciente && document.activeElement === naciente.entrada;
  $("fijados").replaceChildren();
  $("lista").replaceChildren();
  const { archivo, criterio } = parecidos;
  const suyo = grupoDe(archivo.id);
  // Puede haber cambiado de carpeta.
  const ruta = suyo.rutas[suyo.ids.indexOf(archivo.id)];
  const nuevo = grupos.find((g) => g.grupo === naciente?.grupo);
  const quedan = new Map(enFila(repartir()).map((g) => [g.grupo, g]));
  const filas = parecidos.grupos.filter((p) => quedan.has(p.grupo)).map((p) => {
    const g = quedan.get(p.grupo);
    quedan.delete(p.grupo);
    const razon = `${Math.round(100 * p.parecido)} % · ${p.archivo.split("/").at(-1)}`;
    return { g, nodo: entrada(g, p.archivo, razon, g === suyo) };
  });
  const cabecera = crear("div", { className: "referencia" },
    crear("button", {
      className: "abrir", title: `Volver a ${ruta}`, onclick: () => acciones.elegir(suyo.grupo, ruta),
    }, crear("img", { src: archivo.miniatura, alt: "" }), crear("span", { className: "texto" },
      crear("span", { className: "nombre", textContent: `Se parecen a ${archivo.ruta.split("/").at(-1)}` }),
      crear("small", { textContent: `Según: ${criterio.nombre.toLowerCase()}` }))),
    crear("button", {
      className: "accion", textContent: "✕", title: "Volver a la lista de grupos",
      ariaLabel: "Volver a la lista de grupos", onclick: cerrarParecidos,
    }));
  $("resultados").replaceChildren(cabecera, ...(nuevo ? [bautismo(nuevo)] : []), ...conBloques(filas),
    ...(quedan.size ? [rotulo("Sin nada con qué comparar"), ...conEntradas([...quedan.values()])] : []));
  if (escribiendo && nuevo) naciente.entrada.focus();
}

const conEntradas = (suyos) => conBloques(suyos.map((g) => ({ g, nodo: entrada(g) })));

function pintarGrupos() {
  $("resultados").replaceChildren();
  const { fijados, cajas, salas, demas } = repartir();
  const nuevo = grupos.find((g) => g.grupo === naciente?.grupo);
  const escribiendo = naciente && document.activeElement === naciente.entrada;
  $("fijados").replaceChildren(
    ...(nuevo || fijados.length ? [rotulo("Fijados")] : []),
    ...(nuevo ? [bautismo(nuevo)] : []), ...conEntradas(fijados),
  );
  $("fijados").hidden = !$("fijados").children.length;
  $("lista").replaceChildren(
    ...(cajas.length ? [rotulo("Cajas"), ...cajas.map((g) => entrada(g))] : []),
    ...(salas.length ? [rotulo("Salas"), ...salas.map((g) => entrada(g))] : []),
    ...(demas.length ? [rotulo($("orden").selectedOptions[0].textContent), ...conEntradas(demas)] : []),
  );
  if (escribiendo && nuevo) naciente.entrada.focus();
}

const rotulo = (texto) => crear("h3", { textContent: texto });

function resumir(g) {
  if (g.carpeta && cuantosDentro(g)) {
    const dentro = cuantosDentro(g) === 1 ? "1 grupo dentro" : `${cuantosDentro(g)} grupos dentro`;
    return g.archivos ? `${contar(g.archivos, g.tipo)} en su raíz · ${mb(g.octetos)}` : dentro;
  }
  if (!g.archivos) return g.clase === "caja" ? "vacía" : "arrastra algo aquí";
  const cuantos = contar(g.archivos, g.tipo);
  if (g.tipo !== "compilado" || !g.enteros) return `${cuantos} · ${mb(g.octetos)}`;
  return `${cuantos} · ${g.enteros === 1 ? "1 entero" : `${g.enteros} enteros`} en otros archivos`;
}

/* Un grupo se reconoce por lo que tiene dentro; una caja y una sala, por lo que son. */
const portada = (g) => (g.clase !== "grupo" ? crear("span", { className: "emblema" }, dibujar(g.clase))
  : g.portada ? crear("img", { src: g.portada, alt: "", loading: "lazy", draggable: false })
  : crear("span", { className: "hueco" }));

const etiqueta = (g) => crear("span", {
  className: `tipo ${g.tipo ?? ""}`, textContent: g.tipo ? TIPOS[g.tipo].etiqueta : g.carpeta ? "Carpeta" : "Vacío",
});

/* `encontrado`: el archivo por el que ha salido, y `razon`, cómo se dice. `suyo` es el grupo donde ya está
   el archivo con el que se comparan. */
function entrada(g, encontrado, razon = `contiene ${encontrado?.split("/").at(-1)}`, suyo = false) {
  const boton = crear("button", { className: "abrir" }, portada(g),
    crear("span", { className: "texto" },
      crear("span", { className: "nombre", textContent: g.nombre, title: g.nombre }), etiqueta(g),
      crear("small", { textContent: resumir(g) }),
      ...(encontrado ? [crear("small", {
        className: "encontrado", textContent: razon, title: encontrado,
      })] : []),
      ...(suyo ? [crear("small", { className: "suyo", textContent: "está aquí ahora" })] : []),
      ...(g.desactualizado ? [crear("small", { className: "pendiente", textContent: "desactualizado" })] : [])));
  const vacio = !g.archivos && g.clase === "grupo" && !cuantosDentro(g);
  const nodo = destino(crear("div", { className: `grupo ${g.clase === "grupo" ? "" : g.clase}` }, boton, botonFijar(g),
    ...(vacio ? [botonQuitar(g)] : [])), g);
  if (g.clase === "grupo") nodo.dataset.agrupable = g.grupo;
  return movible(nodo, g, () => acciones.elegir(g.grupo, encontrado));
}

function destino(nodo, g) {
  nodo.classList.toggle("desactualizado", g.desactualizado);
  nodo.dataset.destino = g.grupo;
  nodo.dataset.admite = g.admite ?? "";
  return nodo;
}

function botonFijar(g) {
  const nombre = g.fijado ? `Soltar ${g.nombre}` : `Fijar ${g.nombre}`;
  return crear("button", {
    className: "accion fijar", ariaPressed: String(g.fijado), ariaLabel: nombre,
    title: g.fijado ? "Soltar: vuelve a su sitio en la lista" : "Fijar arriba, siempre a la vista",
    onclick: () => intentar(async () => {
      await pedir(`/api/grupos/${g.grupo}/fijar`, { fijado: !g.fijado });
      await cargarLista();
    }),
  });
}

function botonQuitar(g) {
  return crear("button", {
    className: "accion", textContent: "✕", title: "Quitar este grupo vacío", ariaLabel: `Quitar ${g.nombre}`,
    onclick: () => intentar(async () => {
      await pedir(`/api/grupos/${g.grupo}/eliminar`, {});
      await cargarLista();
      if (abierto === g.grupo) await abrirAlguno();
    }),
  });
}

/* Un grupo recién creado: arriba hasta que se decida su nombre, y entonces a su sitio. */

export async function bautizar(numero) {
  if (naciente) await ponerNombre();
  await cargarLista();
  const nombre = nombreDe(numero);
  naciente = {
    grupo: numero,
    entrada: crear("input", {
      maxLength: 80, autocomplete: "off", placeholder: nombre, ariaLabel: `Nombre de ${nombre}`,
    }),
  };
  $("buscar").value = "";
  await cargarLista();
  $("fijados").scrollTop = $("resultados").scrollTop = 0;
  naciente.entrada.focus();
}

function bautismo(g) {
  const formulario = crear("form", { className: "bautismo" }, naciente.entrada,
    crear("button", { className: "accion listo", textContent: "✓", title: "Listo: colocarlo en su sitio", ariaLabel: "Listo" }),
    crear("small", { textContent: g.carpeta ? `Ponle nombre · ${resumir(g)}`
      : g.archivos ? resumir(g) : "Ponle nombre; ya puedes arrastrar algo aquí" }));
  formulario.onsubmit = (e) => {
    e.preventDefault();
    intentar(async () => {
      await ponerNombre();
      await cargarLista();
      ensenar(g.grupo);
      if (enDisco() && abierto !== null) await acciones.abrir(abierto, true);
    });
  };
  return destino(crear("div", { className: "grupo naciente" },
    crear("button", { className: "abrir", ariaLabel: "Ver el grupo nuevo", onclick: () => acciones.elegir(g.grupo) },
      portada(g)), formulario), g);
}

/* Sin escribir nada se queda con el nombre de serie. */
async function ponerNombre() {
  const { grupo, entrada: { value: nombre } } = naciente;
  if (nombre.trim() && existe(grupo)) {
    await pedir(`/api/grupos/${grupo}/renombrar`, { nombre });
    if (abierto === grupo) await acciones.abrir(grupo, true);
  }
  naciente = null;
}

/* Al empezar, y cuando el que se veía deja de estar en la lista. */
export async function abrirAlguno() {
  const { fijados, cajas, salas, demas } = repartir();
  const orden = [...fijados, ...demas, ...cajas, ...salas];
  await acciones.abrir((orden.find((g) => g.archivos) ?? orden[0]).grupo);
}

$("nuevo").onclick = () => {
  if (reunir()) return;
  intentar(async () => {
    const { grupo } = await pedir("/api/grupos", {});
    await bautizar(grupo);
  });
};
iniciarJerarquia({
  elegir: (numero) => acciones.elegir(numero),
  enOrden: () => ordenados().filter((g) => g.clase === "grupo" && tieneFila(g)).map((g) => g.grupo),
  async alCambiar(nuevo, colocados) {
    if (colocados) ponerOrden("manual");
    if (nuevo === null) await cargarLista();
    else await bautizar(nuevo);
    // Sus archivos pueden haber cambiado de carpeta.
    if (abierto !== null) await acciones.abrir(abierto, true);
  },
});
$("buscar").oninput = () => {
  pintarLista();
  $("resultados").scrollTop = 0;
  // Al vaciarlo, la lista vuelve por donde está el que se ve.
  if (!$("buscar").value.trim()) ensenar(abierto);
};
$("buscador").onsubmit = (e) => {
  e.preventDefault();
  const [primero] = buscarGrupos(grupos, $("buscar").value);
  if (primero) acciones.elegir(primero.grupo.grupo, primero.archivo);
};
// Se busca en todos los grupos: pedir un filtro o un orden es volver a la lista. Los parecidos se pueden
// filtrar, pero ya tienen su orden.
$("filtro").onchange = () => intentar(async () => {
  $("buscar").value = "";
  pintarLista();
  if (!document.querySelector('nav [data-abierto="si"]')) await abrirAlguno();
});
const guardado = localStorage.getItem(CLAVE_DEL_ORDEN);
if (guardado in ORDENES) orden = guardado;
function ponerOrden(nuevo) {
  orden = nuevo;
  localStorage.setItem(CLAVE_DEL_ORDEN, orden);
}
$("orden").onchange = () => {
  ponerOrden($("orden").value);
  $("buscar").value = "";
  parecidos = null;
  pintarLista();
  ensenar(abierto);
};
