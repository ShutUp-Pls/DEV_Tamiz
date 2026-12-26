import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { abrirCompilados, cerrarCompilados } from "./compilados.js";
import { $, alDobleClic, avisar, cifrasDeImagen, contar, crear, equis, estrella, intentar, mb, ocultarGlobo,
  ordenar, pedir, reflejable, reflejar } from "./comun.js";
import { abrirAlguno, bautizar, cargarLista, ensenar, existe, iniciarPanel, marcarAbierto } from "./panel.js";
import { abrirPistas, cerrarPistas } from "./pistas.js";
import { abrirVisor, cerrarVisor, enfocarTarjeta, reordenarVisor } from "./visor.js";
import "./barras.js";

let abierto = null;
let mostrados = [];
let tipo = null;
let enEspera = false;
let fiable = true;
// Cómo ha colocado las tarjetas quien compara: ids por grupo, hasta recargar la página.
const colocados = new Map();

/* Grupo abierto. Con `mantener` siguen el punto de reproducción, la página y el desplazamiento. */

async function abrir(numero, mantener = false) {
  abierto = numero;
  marcarAbierto(numero);
  const respuesta = await pedir(`/api/grupos/${numero}`);
  if (abierto !== numero) return; // Se eligió otro mientras tanto.
  const { nombre, archivos, pistas, compilados } = respuesta;
  ({ tipo, enEspera, fiable } = respuesta);
  // Los televisores que siguen encendidos y sus pistas comparten el mismo objeto.
  const previos = new Map(mantener ? mostrados.map((a) => [a.id, a]) : []);
  mostrados = ordenar(archivos.map((a) => Object.assign(previos.get(a.id) ?? {}, a)), colocados.get(numero));
  ocultarGlobo();
  const deVideo = pistas.length > 0;
  const deCompilados = compilados.length > 0;
  const deImagen = !deVideo && !deCompilados && archivos.length > 0;
  titular(nombre, archivos.length ? contar(archivos.length, tipo) : "");
  $("vacio").hidden = archivos.length > 0;
  $("vacio").textContent = invitacion();
  $("imagenes").hidden = !deImagen;
  const altura = mantener ? $("tarjetas").scrollTop : 0;
  const tarjetas = deImagen ? mostrados.map(tarjeta) : [];
  $("rejilla").replaceChildren(...tarjetas);
  $("tarjetas").scrollTop = altura;
  if (deVideo) abrirPistas(numero, pistas, mostrados, { decidir, trasladar, abrirFuera }, mantener);
  else cerrarPistas();
  if (deCompilados) abrirCompilados(compilados, mostrados, { decidir, trasladar, abrirFuera, irA }, mantener);
  else cerrarCompilados();
  if (deImagen) abrirVisor(mostrados, tarjetas, abrirFuera);
  else cerrarVisor();
}

function invitacion() {
  if (tipo === "compilado") {
    return "Aquí llegan solos los compilados que reconoce el análisis. Si se le escapa alguno, arrástralo hasta este grupo.";
  }
  if (enEspera) {
    return `Aquí puedes apartar ${tipo === "video" ? "videos" : "imágenes"} de otros grupos: arrástralos hasta este. `
      + "Se ven sus medidas, pero no compiten ni se descartan.";
  }
  return "Este grupo está vacío. Arrastra hasta él, en el panel izquierdo, videos, imágenes o compilados de otro grupo.";
}

/* Desde un compilado, al grupo que cubre una de sus partes. */
const irA = (numero) => intentar(async () => {
  await abrir(numero);
  ensenar(numero);
});

function tarjeta(a) {
  const nodo = reflejable(crear("article", { tabIndex: -1 },
    crear("img", { src: a.miniatura, alt: "", loading: "lazy", draggable: false }),
    ...estrella(a),
    crear("div", { className: "controles" }, botonCalculo(a), equis(a, decidir)),
    crear("div", { className: "cuerpo" },
      crear("span", { className: "ruta", textContent: a.ruta }),
      crear("span", { className: "datos" }, ...cifrasDeImagen(a)),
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
  const ocultos = !mostrados.length || enEspera || !$("edicion").hidden;
  const deCompilados = tipo === "compilado";
  $("limpiar").hidden = $("marcar").hidden = $("desmarcar").hidden = ocultos;
  $("limpiar").disabled = $("desmarcar").disabled = !elegidos.length;
  $("limpiar").textContent = elegidos.length
    ? `Mover ${elegidos.length} a la papelera · ${mb(octetos)}` : "Mover a la papelera";
  // Sin ninguna sugerida, «todos menos ★» sería todos.
  const coincide = mostrados.every((a) => a.descartado !== a.sugerido);
  $("marcar").disabled = !fiable || coincide || !mostrados.some((a) => a.sugerido);
  $("marcar").textContent = deCompilados ? "Marcar los que sobran" : "Marcar todos menos ★";
  if (deCompilados) $("marcar").disabled = coincide || mostrados.every((a) => a.sugerido);
  $("marcar").title = deCompilados ? "Marca los que ya están enteros en otros videos"
    : fiable ? "Marca todo el grupo y deja solo lo que se sugiere conservar"
    : "Ya no está alguna copia con ★ por la que sobraban otras. Actualiza el grupo con ↻ o vuelve a analizar.";
}

$("marcar").onclick = () => intentar(() => decidir(
  mostrados.filter((a) => !a.sugerido), mostrados.filter((a) => a.sugerido),
));
$("desmarcar").onclick = () => intentar(() => decidir([], marcados()));
$("limpiar").onclick = () => intentar(async () => {
  const numero = abierto;
  const deCompilados = tipo === "compilado";
  const incompletos = marcados().filter((a) => a.sugerido).length;
  const vaciar = deCompilados ? incompletos > 0 : marcados().length === mostrados.length;
  const aviso = !deCompilados ? "Has marcado todo el grupo: no se conservará ninguna copia. ¿Continuar?"
    : `${incompletos === 1 ? "Un compilado marcado tiene" : `${incompletos} compilados marcados tienen`} partes que no están en ningún otro video y se perderían. ¿Continuar?`;
  if (vaciar && !confirm(aviso)) return;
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
  if (!mostrados.length && !existe(abierto)) await abrirAlguno();
}

function trasladar(archivo, destino) {
  return intentar(async () => {
    const { grupo } = await pedir("/api/mover", {
      id: archivo.id, grupo: destino === "nuevo" ? null : Number(destino),
    });
    if (destino === "nuevo") await bautizar(grupo);
    else await cargarLista();
    if (abierto !== null) await abrir(abierto, true);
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
    titular((await pedir(`/api/grupos/${numero}`)).nombre, $("cuenta").textContent);
  });
};
iniciarPanel({
  abrir,
  elegir: (numero) => intentar(async () => {
    await abrir(numero);
    enfocarTarjeta();
  }),
});
await cargarLista();
await abrirAlguno();
