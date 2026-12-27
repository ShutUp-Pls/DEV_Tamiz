/* Panel izquierdo: la lista de grupos, con su buscador, su filtro y su orden. En lugar de la lista puede
   estar la de los que más se parecen a un archivo, hasta que se cierre.

   Arriba, sin moverse al recorrer la lista, van los fijados y el recién creado mientras se le pone
   nombre. Después, los que existen siempre y los demás en el orden elegido. De los bloques de los
   supragrupos, de elegir varios y de arrastrarlos se ocupa `jerarquia`. */

import { buscarGrupos, MAXIMO } from "./buscador.js";
import { $, contar, crear, intentar, mb, pedir, TIPOS } from "./comun.js";
import { abrirEnPanel, conBloques, cuantosDentro, iniciarJerarquia, lugarDe, movible, pintarElegidos,
  recibirGrupos, reunir, tieneFila } from "./jerarquia.js";

const ORDENES = {
  numero: (a, b) => a.grupo - b.grupo,
  nuevos: (a, b) => b.grupo - a.grupo,
  nombre: (a, b) => a.nombre.localeCompare(b.nombre, "es", { numeric: true, sensitivity: "base" }),
  archivos: (a, b) => b.archivos - a.archivos,
  recuperable: (a, b) => b.recuperable - a.recuperable,
  // Los que no tienen sitio empatan, y entonces decide el número.
  manual: (a, b) => lugarDe(a) - lugarDe(b),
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
  for (const nodo of document.querySelectorAll("nav [data-destino]")) {
    const activo = Number(nodo.dataset.destino) === abierto;
    (nodo.querySelector(".abrir") ?? nodo).ariaCurrent = String(activo);
    nodo.dataset.abierto = activo ? "si" : "";
  }
  abrirEnPanel(numero);
}

export async function cargarLista() {
  const [lista, { aplicadas, fallidos }] = await Promise.all([pedir("/api/grupos"), pedir("/api/carpetas")]);
  grupos = lista;
  recibirGrupos(grupos);
  pintarInterruptor(aplicadas, fallidos);
  pintarLista();
}

export const hayCarpetas = () => $("carpetas").ariaChecked === "true";

function pintarInterruptor(aplicadas, fallidos) {
  $("carpetas").ariaChecked = String(aplicadas);
  $("carpetas").classList.toggle("con-fallos", fallidos.length > 0);
  $("carpetas").title = fallidos.length
    ? `No se ha podido mover ${fallidos.length === 1 ? "1 archivo" : `${fallidos.length} archivos`}. Se volverá a intentar con el próximo cambio.\n${fallidos.slice(0, 5).join("\n")}`
    : aplicadas ? "Los supragrupos son carpetas del dataset, y cada cambio las actualiza. Pulsa para devolver los archivos al sitio donde estaban"
    : "Los supragrupos solo existen aquí. Pulsa para convertirlos en carpetas del dataset, con los archivos de sus grupos dentro";
}

export function ensenar(numero) {
  const nodo = document.querySelector(`nav .grupo[data-destino="${numero}"]`)
    ?? document.querySelector(`nav [data-destino="${numero}"]`);
  nodo?.scrollIntoView({ block: "nearest" });
}

/* A dónde puede ir un clip, en el orden en que se ven. */
export function destinosDeVideo() {
  const { fijados, porDefecto, demas } = repartir("", () => true);
  return [...fijados, ...porDefecto, ...demas].filter((g) => admite(g) !== "imagen");
}

/* Los que existen siempre son de un solo tipo; en los demás cabe de todo. */
const admite = (g) => (!g.porDefecto ? "" : g.tipo === "imagen" ? "imagen" : "video");

function ordenados() {
  const orden = ORDENES[$("orden").value];
  return [...grupos].sort((a, b) => orden(a, b) || a.grupo - b.grupo);
}

/* Lo fijado se ve con cualquier filtro. Uno vacío aún no es de ningún tipo: también. */
function repartir(filtro = $("filtro").value, visible = tieneFila) {
  const visibles = ordenados().filter(visible);
  const resto = visibles.filter((g) => !g.fijado && g.grupo !== naciente?.grupo
    && (!filtro || !g.tipo || (admite(g) || g.tipo) === filtro));
  return {
    fijados: visibles.filter((g) => g.fijado && g.grupo !== naciente?.grupo),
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
  if (parecidos && !grupoDe(parecidos.archivo.id)) parecidos = null;
  $("resultados").hidden = !buscando && !parecidos;
  $("fijados").hidden = $("lista").hidden = !$("resultados").hidden;
  pintarTotales();
  // Nunca las dos a la vez: cada grupo está en la página una sola vez.
  if (buscando) pintarResultados(resultados);
  else if (parecidos) pintarParecidos();
  else pintarGrupos();
  marcarAbierto(abierto);
  pintarElegidos();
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
  const { fijados, porDefecto, demas } = repartir();
  const suyo = grupoDe(archivo.id);
  // Puede haber cambiado de carpeta.
  const ruta = suyo.rutas[suyo.ids.indexOf(archivo.id)];
  const nuevo = grupos.find((g) => g.grupo === naciente?.grupo);
  const quedan = new Map([...fijados, ...porDefecto, ...demas].map((g) => [g.grupo, g]));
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
  const { fijados, porDefecto, demas } = repartir();
  const nuevo = grupos.find((g) => g.grupo === naciente?.grupo);
  const escribiendo = naciente && document.activeElement === naciente.entrada;
  $("fijados").replaceChildren(
    ...(nuevo || fijados.length ? [rotulo("Fijados")] : []),
    ...(nuevo ? [bautismo(nuevo)] : []), ...conEntradas(fijados),
  );
  $("fijados").hidden = !$("fijados").children.length;
  $("lista").replaceChildren(
    ...(porDefecto.length ? [rotulo("Por defecto"), ...porDefecto.map((g) => entrada(g))] : []),
    ...(demas.length ? [rotulo($("orden").selectedOptions[0].textContent), ...conEntradas(demas)] : []),
  );
  if (escribiendo && nuevo) naciente.entrada.focus();
}

const rotulo = (texto) => crear("h3", { textContent: texto });

function resumir(g) {
  if (g.supragrupo && cuantosDentro(g)) {
    const dentro = cuantosDentro(g) === 1 ? "1 grupo dentro" : `${cuantosDentro(g)} grupos dentro`;
    return g.archivos ? `${contar(g.archivos, g.tipo)} en su raíz · ${mb(g.recuperable)}` : dentro;
  }
  if (!g.archivos) return "arrastra algo aquí";
  const cuantos = contar(g.archivos, g.tipo);
  if (g.enEspera) return cuantos;
  if (g.tipo !== "compilado") return `${cuantos} · ${mb(g.recuperable)}`;
  if (!g.sobran) return cuantos;
  return `${cuantos} · ${g.sobran === 1 ? "1 sobra" : `${g.sobran} sobran`} · ${mb(g.recuperable)}`;
}

const portada = (g) => (g.portada ? crear("img", { src: g.portada, alt: "", loading: "lazy", draggable: false })
  : crear("span", { className: "hueco" }));

const etiqueta = (g) => crear("span", {
  className: `tipo ${g.tipo ?? ""}`, textContent: g.tipo ? TIPOS[g.tipo].etiqueta : g.supragrupo ? "Supragrupo" : "Vacío",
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
  const vacio = !g.archivos && !g.porDefecto && !cuantosDentro(g);
  const nodo = destino(crear("div", { className: "grupo" }, boton, botonFijar(g),
    vacio ? botonQuitar(g) : botonActualizar(g)), g);
  if (!g.porDefecto) nodo.dataset.agrupable = g.grupo;
  return movible(nodo, g, () => acciones.elegir(g.grupo, encontrado));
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
    crear("small", { textContent: g.supragrupo ? `Ponle nombre · ${resumir(g)}`
      : g.archivos ? resumir(g) : "Ponle nombre; ya puedes arrastrar algo aquí" }));
  formulario.onsubmit = (e) => {
    e.preventDefault();
    intentar(async () => {
      await ponerNombre();
      await cargarLista();
      ensenar(g.grupo);
      if (hayCarpetas() && abierto !== null) await acciones.abrir(abierto, true);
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

$("nuevo").onclick = () => {
  if (reunir()) return;
  intentar(async () => {
    const { grupo } = await pedir("/api/grupos", {});
    await bautizar(grupo);
  });
};
iniciarJerarquia({
  elegir: (numero) => acciones.elegir(numero),
  enOrden: () => ordenados().filter((g) => !g.porDefecto && tieneFila(g)).map((g) => g.grupo),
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
if (guardado in ORDENES) $("orden").value = guardado;
function ponerOrden(orden) {
  $("orden").value = orden;
  localStorage.setItem(CLAVE_DEL_ORDEN, orden);
}
$("orden").onchange = () => {
  ponerOrden($("orden").value);
  $("buscar").value = "";
  parecidos = null;
  pintarLista();
  ensenar(abierto);
};
