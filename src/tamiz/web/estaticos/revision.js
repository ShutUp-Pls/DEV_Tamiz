import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, alDobleClic, avisar, crear, describir, equis, estrella, ocultarGlobo, ordenar, reflejable,
  reflejar } from "./comun.js";
import { abrirPistas, cerrarPistas } from "./pistas.js";
import { abrirVisor, cerrarVisor, enfocarTarjeta, reordenarVisor } from "./visor.js";
import "./barras.js";

const TIPOS = {
  video: { etiqueta: "Video", uno: "video", varios: "videos" },
  imagen: { etiqueta: "Imágenes", uno: "imagen", varios: "imágenes" },
};
const contar = (n, tipo) => `${n} ${n === 1 ? TIPOS[tipo].uno : TIPOS[tipo].varios}`;
const mb = (octetos) => `${(octetos / 1e6).toFixed(1)} MB`;

let grupos = [];
let abierto = null;
let mostrados = [];
let fiable = true;
// Cómo ha colocado las tarjetas quien compara: ids por grupo, hasta recargar la página.
const colocados = new Map();

async function pedir(ruta, cuerpo) {
  const opciones = cuerpo && {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo),
  };
  const respuesta = await fetch(ruta, opciones);
  if (!respuesta.ok) {
    const { error } = await respuesta.json().catch(() => ({}));
    throw new Error(error ?? `${ruta}: ${respuesta.status}`);
  }
  return respuesta.json();
}

async function intentar(accion) {
  try {
    await accion();
  } catch (error) {
    avisar(error.message);
  }
}

/* Panel izquierdo */

// Uno vacío aún no es de ningún tipo: sale con cualquier filtro.
const visibles = () => grupos.filter((g) => !$("filtro").value || !g.tipo || g.tipo === $("filtro").value);

function entrada(g) {
  const resumen = g.tipo ? `${contar(g.archivos, g.tipo)} · ${mb(g.recuperable)}` : "arrastra algo aquí";
  const boton = crear("button", { className: "abrir", onclick: () => intentar(async () => {
    await abrir(g.grupo);
    enfocarTarjeta();
  }) },
    g.tipo ? crear("img", { src: g.portada, alt: "", loading: "lazy" })
      : crear("span", { className: "hueco" }),
    crear("span", { className: "texto" },
      crear("span", { className: "nombre", textContent: g.nombre, title: g.nombre }),
      crear("span", {
        className: `tipo ${g.tipo ?? ""}`, textContent: g.tipo ? TIPOS[g.tipo].etiqueta : "Vacío",
      }),
      crear("small", { textContent: resumen }),
      ...(g.desactualizado ? [crear("small", { className: "pendiente", textContent: "desactualizado" })] : [])));
  const nodo = crear("div", { className: "grupo" }, boton, g.tipo ? botonActualizar(g) : botonQuitar(g));
  nodo.classList.toggle("desactualizado", g.desactualizado);
  nodo.dataset.destino = g.grupo;
  nodo.dataset.tipo = g.tipo ?? "";
  return nodo;
}

function botonActualizar(g) {
  return crear("button", {
    className: "accion", textContent: "↻", disabled: !g.desactualizado, ariaLabel: `Actualizar ${g.nombre}`,
    title: g.desactualizado ? "Recalcular lo que depende del grupo: cifras destacadas, pistas y nota" : "Al día",
    onclick: () => intentar(async () => {
      await pedir(`/api/grupos/${g.grupo}/actualizar`, {});
      await cargarLista();
      // Los demás grupos no cambian: si se está viendo otro, no hay que tocarlo.
      if (abierto === g.grupo) await abrir(abierto, true);
    }),
  });
}

function botonQuitar(g) {
  return crear("button", {
    className: "accion", textContent: "✕", title: "Quitar este grupo vacío", ariaLabel: `Quitar ${g.nombre}`,
    onclick: () => intentar(async () => {
      await pedir(`/api/grupos/${g.grupo}/eliminar`, {});
      if (abierto === g.grupo) abierto = null;
      await cargarLista();
      if (abierto === null) await filtrar();
    }),
  });
}

function marcarAbierto() {
  for (const nodo of $("lista").children) {
    const activo = Number(nodo.dataset.destino) === abierto;
    nodo.querySelector(".abrir").ariaCurrent = String(activo);
    nodo.dataset.abierto = activo ? "si" : "";
  }
}

async function cargarLista() {
  grupos = await pedir("/api/grupos");
  pintarLista();
}

function pintarLista() {
  const lista = visibles();
  const total = lista.reduce((suma, g) => suma + g.recuperable, 0);
  $("totales").textContent = `${lista.length} ${lista.length === 1 ? "grupo" : "grupos"} · ${mb(total)} recuperables`;
  $("lista").replaceChildren(...lista.map(entrada));
  marcarAbierto();
}

function ensenar(numero) {
  $("lista").querySelector(`[data-destino="${numero}"]`)?.scrollIntoView({ block: "nearest" });
}

async function filtrar() {
  pintarLista();
  const lista = visibles();
  if (lista.some((g) => g.grupo === abierto)) return;
  if (lista.length) {
    await abrir(lista[0].grupo);
    return;
  }
  abierto = null;
  mostrados = [];
  cerrarPistas();
  cerrarVisor();
  $("imagenes").hidden = $("vacio").hidden = true;
  titular("No hay grupos de este tipo", "");
}

/* Grupo abierto. Con `mantener` siguen el punto de reproducción, la página y el desplazamiento. */

async function abrir(numero, mantener = false) {
  abierto = numero;
  marcarAbierto();
  const { nombre, archivos, pistas, fiable: vale } = await pedir(`/api/grupos/${numero}`);
  if (abierto !== numero) return; // Se eligió otro mientras tanto.
  fiable = vale;
  // Los televisores que siguen encendidos y sus pistas comparten el mismo objeto.
  const previos = new Map(mantener ? mostrados.map((a) => [a.id, a]) : []);
  mostrados = ordenar(archivos.map((a) => Object.assign(previos.get(a.id) ?? {}, a)), colocados.get(numero));
  ocultarGlobo();
  const deVideo = pistas.length > 0;
  const deImagen = !deVideo && archivos.length > 0;
  titular(nombre, archivos.length ? contar(archivos.length, archivos[0].tipo) : "");
  $("vacio").hidden = archivos.length > 0;
  $("imagenes").hidden = !deImagen;
  const altura = mantener ? $("tarjetas").scrollTop : 0;
  const tarjetas = deImagen ? mostrados.map(tarjeta) : [];
  $("rejilla").replaceChildren(...tarjetas);
  $("tarjetas").scrollTop = altura;
  if (deVideo) abrirPistas(numero, pistas, mostrados, { decidir, trasladar, abrirFuera }, mantener);
  else cerrarPistas();
  if (deImagen) abrirVisor(mostrados, tarjetas, abrirFuera);
  else cerrarVisor();
}

function tarjeta(a) {
  const nodo = reflejable(crear("article", { tabIndex: -1 },
    crear("img", { src: a.miniatura, alt: "", loading: "lazy", draggable: false }),
    ...estrella(a),
    crear("div", { className: "controles" }, botonCalculo(a), equis(a, decidir)),
    crear("div", { className: "cuerpo" },
      crear("span", { className: "ruta", textContent: a.ruta }),
      crear("span", { className: "datos", textContent: describir(a) }),
      crear("span", { className: "datos", textContent: a.motivo }))), a);
  nodo.title = "Doble clic o Enter para abrirla en tu visor de imágenes";
  alDobleClic(nodo, () => abrirFuera(a));
  arrastrable(nodo, a, trasladar, {
    vecino: (debajo) => {
      const otra = debajo?.closest("#rejilla article") ?? null;
      return otra === nodo ? null : otra;
    },
    intercambiar: (otra) => intercambiar(nodo, otra),
  });
  return nodo;
}

/* Las dos tarjetas cambian de sitio y las demás no se mueven: lo ya colocado no se descoloca. */
function intercambiar(una, otra) {
  const nodos = [...$("rejilla").children];
  const [i, j] = [nodos.indexOf(una), nodos.indexOf(otra)];
  const hueco = crear("span");
  una.replaceWith(hueco);
  otra.replaceWith(una);
  hueco.replaceWith(otra);
  [mostrados[i], mostrados[j]] = [mostrados[j], mostrados[i]];
  colocados.set(abierto, mostrados.map((a) => a.id));
  reordenarVisor(mostrados, mostrados[j]);
}

function abrirFuera(archivo) {
  return intentar(() => pedir(`/api/archivos/${archivo.id}/abrir`, {}));
}

async function decidir(descartar, conservar) {
  const ids = (archivos) => archivos.map((a) => a.id);
  await pedir("/api/decidir", { descartar: ids(descartar), conservar: ids(conservar) });
  for (const a of descartar) a.descartado = true;
  for (const a of conservar) a.descartado = false;
  [...descartar, ...conservar].forEach(reflejar);
  prepararLimpieza();
}

/* Limpieza del grupo abierto */

const marcados = () => mostrados.filter((a) => a.descartado);

function prepararLimpieza() {
  const elegidos = marcados();
  const octetos = elegidos.reduce((suma, a) => suma + a.tamano, 0);
  const ocultos = !mostrados.length || !$("edicion").hidden;
  $("limpiar").hidden = $("marcar").hidden = $("desmarcar").hidden = ocultos;
  $("limpiar").disabled = $("desmarcar").disabled = !elegidos.length;
  $("limpiar").textContent = elegidos.length
    ? `Mover ${elegidos.length} a la papelera · ${mb(octetos)}` : "Mover a la papelera";
  // Sin ninguna sugerida, «todos menos ★» sería todos.
  const coincide = mostrados.every((a) => a.descartado !== a.sugerido);
  $("marcar").disabled = !fiable || coincide || !mostrados.some((a) => a.sugerido);
  $("marcar").title = fiable ? "Marca todo el grupo y deja solo lo que se sugiere conservar"
    : "Ya no está alguna copia con ★ por la que sobraban otras. Actualiza el grupo con ↻ o vuelve a analizar.";
}

$("marcar").onclick = () => intentar(() => decidir(
  mostrados.filter((a) => !a.sugerido), mostrados.filter((a) => a.sugerido),
));
$("desmarcar").onclick = () => intentar(() => decidir([], marcados()));
$("limpiar").onclick = () => intentar(async () => {
  const numero = abierto;
  const vaciar = marcados().length === mostrados.length;
  if (vaciar && !confirm("Has marcado todo el grupo: no se conservará ninguna copia. ¿Continuar?")) return;
  $("limpiar").disabled = true;
  try {
    const { movidos, octetos, quedan } = await pedir(
      `/api/grupos/${numero}/limpiar`, { archivos: marcados().map((a) => a.id), vaciar },
    );
    const cuantos = movidos === 1 ? "1 archivo movido" : `${movidos} archivos movidos`;
    const resto = quedan > 1 ? ` Quedan ${quedan}.` : quedan ? " Queda 1." : "";
    avisar(`${cuantos} a la papelera (${mb(octetos)}).${resto}`);
  } finally {
    // También si falló a medias: lo que se ve debe ser lo que hay.
    await cargarLista();
    if (abierto === numero) await reabrir();
  }
});

/* Un grupo que se queda con un solo archivo sale de la lista, pero se sigue viendo. */
async function reabrir() {
  await abrir(abierto, true);
  if (mostrados.length || grupos.some((g) => g.grupo === abierto)) return;
  abierto = null;
  await filtrar();
}

function trasladar(archivo, destino) {
  return intentar(async () => {
    const { grupo } = await pedir("/api/mover", {
      id: archivo.id, grupo: destino === "nuevo" ? null : Number(destino),
    });
    await cargarLista();
    if (abierto !== null) await abrir(abierto, true);
    if (destino === "nuevo") ensenar(grupo);
  });
}

/* Nombre del grupo */

function titular(nombre, cuenta) {
  $("titulo").textContent = nombre;
  $("cuenta").textContent = cuenta;
  $("edicion").hidden = true;
  $("titulo").hidden = $("cuenta").hidden = false;
  $("renombrar").hidden = abierto === null;
  prepararLimpieza();
}

$("renombrar").onclick = () => {
  $("nombre-grupo").value = $("titulo").textContent;
  for (const id of ["titulo", "cuenta", "renombrar", "limpiar", "marcar", "desmarcar"]) $(id).hidden = true;
  $("edicion").hidden = false;
  $("nombre-grupo").select();
};
$("cancelar").onclick = () => titular($("titulo").textContent, $("cuenta").textContent);
$("edicion").onsubmit = (e) => {
  e.preventDefault();
  const numero = abierto;
  intentar(async () => {
    await pedir(`/api/grupos/${numero}/renombrar`, { nombre: $("nombre-grupo").value });
    await cargarLista();
    if (abierto !== numero) return;
    titular(grupos.find((g) => g.grupo === numero).nombre, $("cuenta").textContent);
  });
};
$("nuevo").onclick = () => intentar(async () => {
  const { grupo } = await pedir("/api/grupos", {});
  await cargarLista();
  ensenar(grupo);
});
$("filtro").onchange = () => intentar(filtrar);

await cargarLista();
await filtrar();
