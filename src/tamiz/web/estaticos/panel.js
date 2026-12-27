/* Panel izquierdo: la lista de grupos, con su buscador, su filtro y su orden. En lugar de la lista puede
   estar la de los que más se parecen a un archivo, hasta que se cierre.

   Arriba, sin moverse al recorrer la lista, van los fijados y el recién creado mientras se le pone
   nombre. Después, los que existen siempre y los demás en el orden elegido. */

import { buscarGrupos, MAXIMO } from "./buscador.js";
import { $, contar, crear, intentar, mb, pedir, TIPOS } from "./comun.js";

const ORDENES = {
  numero: (a, b) => a.grupo - b.grupo,
  nuevos: (a, b) => b.grupo - a.grupo,
  nombre: (a, b) => a.nombre.localeCompare(b.nombre, "es", { numeric: true, sensitivity: "base" }),
  archivos: (a, b) => b.archivos - a.archivos,
  recuperable: (a, b) => b.recuperable - a.recuperable,
};
const CLAVE_DEL_ORDEN = "tamiz.orden";

let grupos = [];
let abierto = null;
/* El grupo que espera nombre: { grupo, entrada }. La entrada es siempre la misma, para que lo
   escrito sobreviva a los cambios de la lista. */
let naciente = null;
/* { archivo, criterio, grupos }: a qué se parecen los grupos y según qué. Los da el servidor en orden:
   { grupo, parecido, archivo }, con el archivo de ese grupo por el que se parece. */
let parecidos = null;
let acciones = {};

/* `abrir(numero, mantener)` enseña un grupo; `elegir(numero, ruta)`, porque alguien lo pulsó,
   quizá buscando ese archivo; `alCambiar()` se llama con cada cambio de la lista. */
export function iniciarPanel(suyas) {
  acciones = suyas;
}

export const existe = (numero) => grupos.some((g) => g.grupo === numero);

export const nombreDe = (numero) => grupos.find((g) => g.grupo === numero)?.nombre ?? `Grupo ${numero}`;

export function marcarAbierto(numero) {
  abierto = numero;
  for (const nodo of document.querySelectorAll("aside .grupo")) {
    const activo = Number(nodo.dataset.destino) === abierto;
    nodo.querySelector(".abrir").ariaCurrent = String(activo);
    nodo.dataset.abierto = activo ? "si" : "";
  }
}

export async function cargarLista() {
  grupos = await pedir("/api/grupos");
  pintarLista();
}

export function ensenar(numero) {
  document.querySelector(`aside [data-destino="${numero}"]`)?.scrollIntoView({ block: "nearest" });
}

/* A dónde puede ir un clip, en el orden en que se ven. */
export function destinosDeVideo() {
  const { fijados, porDefecto, demas } = repartir("");
  return [...fijados, ...porDefecto, ...demas].filter((g) => admite(g) !== "imagen");
}

/* Los que existen siempre son de un solo tipo; en los demás cabe de todo. */
const admite = (g) => (!g.porDefecto ? "" : g.tipo === "imagen" ? "imagen" : "video");

/* Lo fijado se ve con cualquier filtro. Uno vacío aún no es de ningún tipo: también. */
function repartir(filtro = $("filtro").value) {
  const orden = ORDENES[$("orden").value];
  const ordenados = [...grupos].sort((a, b) => orden(a, b) || a.grupo - b.grupo);
  const resto = ordenados.filter((g) => !g.fijado && g.grupo !== naciente?.grupo
    && (!filtro || !g.tipo || (admite(g) || g.tipo) === filtro));
  return {
    fijados: ordenados.filter((g) => g.fijado && g.grupo !== naciente?.grupo),
    // El orden elegido es para los demás: estos tres siempre están en el mismo sitio.
    porDefecto: ["video", "imagen", "compilado"].flatMap(
      (tipo) => resto.filter((g) => g.porDefecto && g.tipo === tipo)),
    demas: resto.filter((g) => !g.porDefecto),
  };
}

function pintarLista() {
  const resultados = buscarGrupos(grupos, $("buscar").value);
  const buscando = Boolean($("buscar").value.trim());
  // El archivo ya no está: no hay a qué parecerse.
  if (parecidos && !grupoDe(parecidos.archivo.ruta)) parecidos = null;
  $("resultados").hidden = !buscando && !parecidos;
  $("fijados").hidden = $("lista").hidden = !$("resultados").hidden;
  pintarTotales();
  // Nunca las dos a la vez: cada grupo está en la página una sola vez.
  if (buscando) pintarResultados(resultados);
  else if (parecidos) pintarParecidos();
  else pintarGrupos();
  marcarAbierto(abierto);
  acciones.alCambiar();
}

function pintarTotales() {
  const { fijados, porDefecto, demas } = repartir();
  const todos = [...fijados, ...porDefecto, ...demas];
  const cuantos = todos.filter((g) => !g.porDefecto).length;
  const total = todos.reduce((suma, g) => suma + g.recuperable, 0);
  $("totales").textContent = `${cuantos} ${cuantos === 1 ? "grupo" : "grupos"} · ${mb(total)} recuperables`;
}

function pintarResultados(resultados) {
  $("fijados").replaceChildren();
  $("lista").replaceChildren();
  const cuantos = resultados.length;
  const texto = !cuantos ? "Ningún grupo ni archivo se parece a eso"
    : cuantos === 1 ? "1 grupo encontrado"
    : cuantos === MAXIMO ? `Los ${MAXIMO} que más se parecen` : `${cuantos} grupos encontrados`;
  $("resultados").replaceChildren(rotulo(texto), ...resultados.map(({ grupo, archivo }) => entrada(grupo, archivo)));
}

/* Los grupos por lo que se parecen a un archivo */

const grupoDe = (ruta) => grupos.find((g) => g.rutas.includes(ruta));

export const criterioPuesto = (ruta) => (parecidos?.archivo.ruta === ruta ? parecidos.criterio.clave : null);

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
  const { fijados, porDefecto, demas } = repartir();
  const suyo = grupoDe(archivo.ruta);
  const nuevo = grupos.find((g) => g.grupo === naciente?.grupo);
  const quedan = new Map([...fijados, ...porDefecto, ...demas].map((g) => [g.grupo, g]));
  const filas = parecidos.grupos.filter((p) => quedan.has(p.grupo)).map((p) => {
    const g = quedan.get(p.grupo);
    quedan.delete(p.grupo);
    return entrada(g, p.archivo, `${Math.round(100 * p.parecido)} % · ${p.archivo.split("/").at(-1)}`, g === suyo);
  });
  const cabecera = crear("div", { className: "referencia" },
    crear("button", {
      className: "abrir", title: `Volver a ${archivo.ruta}`, onclick: () => acciones.elegir(suyo.grupo, archivo.ruta),
    }, crear("img", { src: archivo.miniatura, alt: "" }), crear("span", { className: "texto" },
      crear("span", { className: "nombre", textContent: `Se parecen a ${archivo.ruta.split("/").at(-1)}` }),
      crear("small", { textContent: `Según: ${criterio.nombre.toLowerCase()}` }))),
    crear("button", {
      className: "accion", textContent: "✕", title: "Volver a la lista de grupos",
      ariaLabel: "Volver a la lista de grupos", onclick: cerrarParecidos,
    }));
  $("resultados").replaceChildren(cabecera, ...(nuevo ? [bautismo(nuevo)] : []), ...filas,
    ...(quedan.size ? [rotulo("Sin nada con qué comparar"), ...[...quedan.values()].map((g) => entrada(g))] : []));
  if (escribiendo && nuevo) naciente.entrada.focus();
}

function pintarGrupos() {
  $("resultados").replaceChildren();
  const { fijados, porDefecto, demas } = repartir();
  const nuevo = grupos.find((g) => g.grupo === naciente?.grupo);
  const escribiendo = naciente && document.activeElement === naciente.entrada;
  $("fijados").replaceChildren(
    ...(nuevo || fijados.length ? [rotulo("Fijados")] : []),
    ...(nuevo ? [bautismo(nuevo)] : []), ...fijados.map((g) => entrada(g)),
  );
  $("fijados").hidden = !$("fijados").children.length;
  $("lista").replaceChildren(
    ...(porDefecto.length ? [rotulo("Por defecto"), ...porDefecto.map((g) => entrada(g))] : []),
    ...(demas.length ? [rotulo($("orden").selectedOptions[0].textContent), ...demas.map((g) => entrada(g))] : []),
  );
  if (escribiendo && nuevo) naciente.entrada.focus();
}

const rotulo = (texto) => crear("h3", { textContent: texto });

function resumir(g) {
  if (!g.archivos) return "arrastra algo aquí";
  const cuantos = contar(g.archivos, g.tipo);
  if (g.enEspera) return cuantos;
  if (g.tipo !== "compilado") return `${cuantos} · ${mb(g.recuperable)}`;
  if (!g.sobran) return cuantos;
  return `${cuantos} · ${g.sobran === 1 ? "1 sobra" : `${g.sobran} sobran`} · ${mb(g.recuperable)}`;
}

const portada = (g) => (g.portada ? crear("img", { src: g.portada, alt: "", loading: "lazy" })
  : crear("span", { className: "hueco" }));

const etiqueta = (g) => crear("span", {
  className: `tipo ${g.tipo ?? ""}`, textContent: g.tipo ? TIPOS[g.tipo].etiqueta : "Vacío",
});

/* `encontrado`: el archivo por el que ha salido, y `razon`, cómo se dice. `suyo` es el grupo donde ya está
   el archivo con el que se comparan. */
function entrada(g, encontrado, razon = `contiene ${encontrado?.split("/").at(-1)}`, suyo = false) {
  const boton = crear("button", { className: "abrir", onclick: () => acciones.elegir(g.grupo, encontrado) },
    portada(g),
    crear("span", { className: "texto" },
      crear("span", { className: "nombre", textContent: g.nombre, title: g.nombre }), etiqueta(g),
      crear("small", { textContent: resumir(g) }),
      ...(encontrado ? [crear("small", {
        className: "encontrado", textContent: razon, title: encontrado,
      })] : []),
      ...(suyo ? [crear("small", { className: "suyo", textContent: "está aquí ahora" })] : []),
      ...(g.desactualizado ? [crear("small", { className: "pendiente", textContent: "desactualizado" })] : [])));
  const vacio = !g.archivos && !g.porDefecto;
  return destino(crear("div", { className: "grupo" }, boton, botonFijar(g),
    vacio ? botonQuitar(g) : botonActualizar(g)), g);
}

function destino(nodo, g) {
  nodo.classList.toggle("desactualizado", g.desactualizado);
  nodo.dataset.destino = g.grupo;
  nodo.dataset.admite = admite(g);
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

function botonActualizar(g) {
  const compite = !g.enEspera && g.tipo !== "compilado";
  const alDia = compite ? "Al día" : g.enEspera ? "Aquí no se compara nada: no hay qué actualizar"
    : "Los compilados están siempre al día";
  return crear("button", {
    className: "accion", textContent: "↻", disabled: !g.desactualizado, ariaLabel: `Actualizar ${g.nombre}`,
    title: g.desactualizado ? "Recalcular lo que depende del grupo: cifras destacadas, pistas y nota" : alDia,
    onclick: () => intentar(async () => {
      await pedir(`/api/grupos/${g.grupo}/actualizar`, {});
      await cargarLista();
      // Los demás grupos no cambian: si se está viendo otro, no hay que tocarlo.
      if (abierto === g.grupo) await acciones.abrir(abierto, true);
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
  naciente = {
    grupo: numero,
    entrada: crear("input", {
      maxLength: 80, autocomplete: "off", placeholder: `Grupo ${numero}`, ariaLabel: "Nombre del grupo nuevo",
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
    crear("small", { textContent: g.archivos ? resumir(g) : "Ponle nombre; ya puedes arrastrar algo aquí" }));
  formulario.onsubmit = (e) => {
    e.preventDefault();
    intentar(async () => {
      await ponerNombre();
      await cargarLista();
      ensenar(g.grupo);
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
  const { fijados, porDefecto, demas } = repartir();
  const orden = [...fijados, ...demas, ...porDefecto];
  await acciones.abrir((orden.find((g) => g.archivos) ?? orden[0]).grupo);
}

$("nuevo").onclick = () => intentar(async () => {
  const { grupo } = await pedir("/api/grupos", {});
  await bautizar(grupo);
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
  if (!document.querySelector('aside .grupo[data-abierto="si"]')) await abrirAlguno();
});
const guardado = localStorage.getItem(CLAVE_DEL_ORDEN);
if (guardado in ORDENES) $("orden").value = guardado;
$("orden").onchange = () => {
  localStorage.setItem(CLAVE_DEL_ORDEN, $("orden").value);
  $("buscar").value = "";
  parecidos = null;
  pintarLista();
  ensenar(abierto);
};
