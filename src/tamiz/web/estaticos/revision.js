import { arrastrable } from "./arrastre.js";
import { botonCalculo, iniciarCalculo } from "./calculo.js";
import { abrirCompilados, cerrarCompilados, enfocarUso } from "./compilados.js";
import { $, alDobleClic, avisar, cifrasDeTarjeta, contar, crear, dibujar, hayDialogo, intentar, mb, ocultarGlobo,
  ordenar, pedir, pedirConAvance, recolocar, tipoDe } from "./comun.js";
import { abrirSiHaceFalta, iniciarCircuito, repasar } from "./circuito.js";
import { bloquear } from "./espera.js";
import { iniciarFotograma } from "./fotograma.js";
import { abrirHistorial, iniciarHistorial } from "./historial.js";
import { apartados, botonOjo, ponerEstado, reflejable, siguienteEstado, sinApartados } from "./ojo.js";
import { abrirAlguno, bautizar, cargarLista, enDisco, ensenar, existe, iniciarPanel, marcarAbierto,
  nombreDe } from "./panel.js";
import { botonParecidos } from "./parecidos.js";
import { abrirPistas, cerrarPistas, mostrarPista, refrescarPistas, repartirTelevisores } from "./pistas.js";
import { confirmarPapelera } from "./preguntas.js";
import { ofrecerDestinos } from "./recortes.js";
import { anunciar, conservarElegidos, deArchivos, elegible, elegirSolo, enPanel, estaElegido, iniciarSeleccion,
  losElegidos, recuadro, vaciar } from "./seleccion.js";
import { contarSimbolos, insignias } from "./simbolos.js";
import { minutos } from "./tiempo.js";
import { abrirVisor, cerrarVisor, enfocarTarjeta, mostrarImagen, refrescarVisor,
  reordenarVisor } from "./visor.js";
import "./barras.js";

const MUCHAS = 200;

let abierto = null;
let mostrados = [];
let tipo = null;
/* "grupo", "caja" o "sala": de eso depende qué se ve y qué se puede hacer. */
let clase = "grupo";
let carpeta = false;
/* Cuántos grupos contiene. */
let dentro = 0;
// Cómo ha colocado las tarjetas quien compara: ids por grupo, hasta recargar la página.
const colocados = new Map();

/* Grupo abierto. Con `mantener` siguen el punto de reproducción, la página y el desplazamiento. */

async function abrir(numero, mantener = false) {
  abierto = numero;
  marcarAbierto(numero);
  const respuesta = await pedir(`/api/grupos/${numero}${sinApartados()}`);
  if (abierto !== numero) return; // Se eligió otro mientras tanto.
  const { nombre, archivos, pistas, compilados } = respuesta;
  ({ tipo, clase, carpeta, dentro } = respuesta);
  // Los televisores que siguen encendidos y sus pistas comparten el mismo objeto.
  const previos = new Map(mantener ? mostrados.map((a) => [a.id, a]) : []);
  mostrados = ordenar(archivos.map((a) => Object.assign(previos.get(a.id) ?? {}, a)), colocados.get(numero));
  // Fuera de un grupo no hay a quién parecerse, ni nadie a quien apartar para comparar a los demás.
  contarSimbolos(clase === "grupo" ? mostrados : []);
  if (clase === "caja") ponerEstado(mostrados, "visible");
  ocultarGlobo();
  const deVideo = pistas.length > 0;
  const deCompilados = compilados.length > 0;
  const enTarjetas = !deVideo && !deCompilados && archivos.length > 0;
  titular(nombre, archivos.length ? contar(archivos.length, tipo) : "");
  $("vacio").hidden = archivos.length > 0;
  $("vacio").textContent = invitacion();
  $("fichas").hidden = !enTarjetas;
  const altura = mantener ? $("tarjetas").scrollTop : 0;
  const tarjetas = enTarjetas ? mostrados.map(tarjeta) : [];
  $("rejilla").classList.toggle("muchas", tarjetas.length > MUCHAS);
  $("rejilla").replaceChildren(...tarjetas);
  $("tarjetas").scrollTop = altura;
  if (!mantener) vaciar();
  const acciones = { mirar, trasladar, abrirFuera, irA, irAUso, crearClips, montar };
  if (deVideo) abrirPistas(numero, pistas, mostrados, acciones, mantener);
  else cerrarPistas();
  if (deCompilados) abrirCompilados(compilados, mostrados, acciones, mantener);
  else cerrarCompilados();
  if (enTarjetas) abrirVisor(mostrados, tarjetas, acciones, clase === "caja");
  else cerrarVisor();
  conservarElegidos(mostrados);
}

function invitacion() {
  if (clase === "sala") {
    return "Aquí llegan solos los compilados que reconoce el análisis. Si se le escapa alguno, arrástralo hasta esta sala para ver si todas sus partes están en otros archivos.";
  }
  if (clase === "caja") {
    const quienes = {
      video: "Aquí llegan solos los videos que no son de ningún grupo, y puedes dejar otros arrastrándolos.",
      imagen: "Aquí llegan solas las imágenes que no son de ningún grupo, y puedes dejar otras arrastrándolas.",
      mixto: "Arrastra hasta aquí los videos y las imágenes que quieras apartar.",
    }[tipo];
    return `${quienes} Cada archivo se mira a solas, sin compararse con los demás.`;
  }
  if (carpeta && dentro) {
    return `Esta carpeta no tiene archivos sueltos: solo ${dentro === 1 ? "el grupo que contiene" : `los ${dentro} grupos que contiene`}. Si arrastras archivos hasta su bloque, se verán y se compararán aquí, sin contar con los de esos grupos.`;
  }
  return "Este grupo está vacío. Arrastra hasta él, en el panel izquierdo, videos o imágenes de otro grupo.";
}

/* Desde un compilado, al grupo que cubre una de sus partes. */
const irA = (numero) => intentar(async () => {
  await abrir(numero);
  ensenar(numero);
});

/* Y al revés: desde un archivo, a la parte del compilado que cubre. */
const irAUso = (uso, fuente) => intentar(async () => {
  if (abierto !== uso.grupo) {
    await abrir(uso.grupo);
    ensenar(uso.grupo);
  }
  enfocarUso(uso, fuente);
});

/* Un clip por intervalo. Devuelve si se han creado. */
function crearClips(archivo, intervalos, destino) {
  const varios = intervalos.length > 1;
  return intentar(async () => {
    const { grupo, rutas } = await bloquear(varios ? "Creando los clips" : "Creando el clip", async (avanzar) => {
      const cuerpo = { archivo: archivo.id, intervalos, grupo: destino === "nuevo" ? null : Number(destino) };
      const hecho = await pedirConAvance("/api/clips", cuerpo,
        ({ parte, van, total }) => avanzar(parte, varios ? `Clip ${van} de ${total}` : "Recortando"));
      await recargar();
      return hecho;
    });
    // Después del bloqueo, que no deja escribir el nombre.
    if (destino === "nuevo") await bautizar(grupo);
    const donde = nombreDe(grupo);
    avisar(varios ? `${rutas.length} clips creados en «${donde}».` : `Clip creado en «${donde}»: ${rutas[0]}`);
  });
}

/* Un solo video, sin esos intervalos o solo con ellos. Con `sustituir` ocupa el sitio del que había, que va a
   la papelera; si no, es una copia. Devuelve si se ha creado. */
function montar(archivo, intervalos, { quitar, sustituir, destino }) {
  return intentar(async () => {
    const cuerpo = {
      archivo: archivo.id, intervalos, montar: quitar ? "quitar" : "dejar", sustituir,
      grupo: destino === "nuevo" ? null : Number(destino),
    };
    const titulo = sustituir ? "Recortando el archivo" : quitar ? "Creando una copia sin lo seleccionado"
      : "Creando una copia solo con lo seleccionado";
    const { grupo, rutas } = await bloquear(titulo, async (avanzar) => {
      const hecho = await pedirConAvance("/api/clips", cuerpo, ({ parte }) => avanzar(parte, "Uniendo lo que queda"));
      await recargar();
      return hecho;
    });
    if (!sustituir && destino === "nuevo") await bautizar(grupo);
    avisar(sustituir ? `Recortado: ${rutas[0]}. El original está en la papelera del sistema, y con Ctrl+Z vuelve.`
      : `Copia creada en «${nombreDe(grupo)}»: ${rutas[0]}`);
  });
}

/* Hay un archivo nuevo, que puede ser justo lo que le faltaba al compilado que se está viendo. */
async function recargar() {
  await cargarLista();
  await abrir(abierto, true);
}

/* Lleva las carpetas al disco, o devuelve cada archivo a donde estaba. */
const moverDisco = () => intentar(async () => {
  const aplicar = !enDisco();
  const titulo = aplicar ? "Llevando los archivos a sus carpetas" : "Devolviendo los archivos a su sitio";
  const { movidos, fallidos } = await bloquear(titulo, async (avanzar) => {
    const hecho = await pedirConAvance("/api/disco", { aplicar },
      ({ parte, van, total }) => avanzar(parte, `${van} de ${total} archivos`));
    await recargar();
    return hecho;
  });
  const cuantos = movidos === 1 ? "1 archivo" : `${movidos} archivos`;
  const hecho = aplicar ? (movidos ? `${cuantos} en sus carpetas.`
    : "Activado: las carpetas se crearán en el disco en cuanto tengan archivos.")
    : movidos ? `${cuantos} de vuelta en su sitio. Las carpetas siguen en Tamiz.` : "Las carpetas solo existen en Tamiz.";
  avisar(fallidos.length ? `${hecho} No se ha podido con ${fallidos.length}: ${fallidos[0]}` : hecho);
});
$("disco").onclick = moverDisco;

/* Desde la tarjeta de información de otro archivo: lo elige y lo pone a la vista. */
function mostrarArchivo(id) {
  const archivo = mostrados.find((a) => a.id === id);
  if (!archivo) return; // La tarjeta puede ser de un archivo de otro grupo, visto desde un compilado.
  elegirSolo(archivo);
  mostrarImagen(id);
  mostrarPista(id);
}

function tarjeta(a) {
  const nodo = reflejable(crear("article", { tabIndex: -1 },
    crear("img", { src: a.miniatura, alt: "", loading: "lazy", draggable: false }),
    insignias(a, irAUso),
    crear("div", { className: "controles" }, ...(clase === "caja" ? [] : [botonOjo(a, mirar)]), botonCalculo(a)),
    ...(a.tipo === "video" ? [crear("span", { className: "dura", textContent: `▶ ${minutos(a.duracion, 0)}` })] : []),
    botonParecidos(a, "Ordenar grupos"),
    crear("div", { className: "cuerpo" },
      crear("span", { className: "ruta", textContent: a.ruta }),
      crear("span", { className: "datos cifras", textContent: cifrasDeTarjeta(a) }),
      crear("span", { className: "datos motivo", textContent: a.motivo }))), a);
  nodo.title = `Doble clic o Enter para ${a.tipo === "video" ? "abrirlo en tu reproductor" : "abrirla en tu visor de imágenes"}`;
  alDobleClic(nodo, () => abrirFuera(a));
  arrastrable(nodo, a, trasladar, {
    orden: () => mostrados,
    vecino: (debajo, ids) => {
      const otra = debajo?.closest("#rejilla article") ?? null;
      return otra && !ids.includes(Number(otra.dataset.refleja)) ? otra : null;
    },
    intercambiar: (otra, ids) => colocarJuntoA(ids, Number(otra.dataset.refleja)),
  });
  return elegible(nodo, a);
}

function colocarJuntoA(ids, destino) {
  const nodos = new Map([...$("rejilla").children].map((nodo) => [Number(nodo.dataset.refleja), nodo]));
  mostrados = recolocar(mostrados, ids, destino);
  const altura = $("tarjetas").scrollTop;
  $("rejilla").replaceChildren(...mostrados.map((a) => nodos.get(a.id)));
  $("tarjetas").scrollTop = altura;
  colocados.set(abierto, mostrados.map((a) => a.id));
  reordenarVisor(mostrados, mostrados.find((a) => a.id === ids[0]));
}

function abrirFuera(archivo) {
  return intentar(() => pedir(`/api/archivos/${archivo.id}/abrir`, {}));
}

/* El ojo de uno de los elegidos vale para todos: los demás toman su mismo estado. */
function mirar(archivo) {
  const antes = sinApartados();
  ponerEstado(estaElegido(archivo) ? losElegidos() : [archivo], siguienteEstado(archivo));
  repartirTelevisores();
  refrescarVisor();
  // De opaco a oculto no cambia con quién se compara. Sin esperar: se pueden seguir pulsando otros.
  if (sinApartados() !== antes) intentar(compararDeNuevo);
}

let comparacion = 0;
/* Lo que se ha apartado con el ojo no cuenta: cambia quién es el mayor y el menor de los que quedan. */
async function compararDeNuevo() {
  if (clase !== "grupo") return;
  comparacion += 1;
  const [numero, turno] = [abierto, comparacion];
  const { rehecho } = await pedir(`/api/grupos/${numero}/comparar`, {});
  if (rehecho) {
    // Estaba desactualizado: además de los símbolos, han cambiado las pistas y la nota.
    await cargarLista();
    if (abierto === numero) await abrir(numero, true);
    return;
  }
  const nuevo = await pedir(`/api/grupos/${numero}${sinApartados()}`);
  // Se ha abierto otro o se ha vuelto a usar un ojo: esta respuesta ya es vieja.
  if (abierto !== numero || turno !== comparacion) return;
  const nuevos = new Map(nuevo.archivos.map((a) => [a.id, a]));
  ocultarGlobo();
  for (const a of mostrados) {
    const { cifras, rasgos, motivo } = nuevos.get(a.id) ?? a;
    Object.assign(a, { cifras, rasgos, motivo });
  }
  contarSimbolos(mostrados);
  for (const nodo of $("rejilla").children) {
    const archivo = mostrados.find((a) => a.id === Number(nodo.dataset.refleja));
    nodo.querySelector(".cifras").textContent = cifrasDeTarjeta(archivo);
    nodo.querySelector(".motivo").textContent = archivo.motivo;
    nodo.querySelector(".insignias").replaceWith(insignias(archivo, irAUso));
  }
  refrescarPistas();
  refrescarVisor();
}

/* Limpieza del grupo abierto: lo seleccionado, a la papelera del sistema */

function prepararLimpieza() {
  const elegidos = losElegidos();
  const octetos = elegidos.reduce((suma, a) => suma + a.tamano, 0);
  const editando = !$("edicion").hidden;
  $("limpiar").hidden = !mostrados.length || clase === "caja" || editando;
  $("limpiar").disabled = !elegidos.length;
  $("limpiar").textContent = elegidos.length
    ? `Mover ${elegidos.length} a la papelera · ${mb(octetos)}` : "Mover a la papelera";
  $("decisivos").hidden = !mostrados.length || clase !== "grupo" || editando;
}

$("limpiar").onclick = () => intentar(async () => {
  const [pega] = loQueSePierde(losElegidos());
  if (!pega || confirm(`${pega} ¿Continuar?`)) await tirar(losElegidos(), Boolean(pega));
});

/* Contenido del que no quedaría ninguna copia. */
function loQueSePierde(archivos) {
  if (clase === "sala") {
    const incompletos = archivos.filter((a) => a.falta).length;
    return incompletos ? [`${incompletos === 1 ? "Un compilado tiene" : `${incompletos} compilados tienen`} partes que no están en ningún otro archivo.`] : [];
  }
  return archivos.length === mostrados.length ? ["Es todo el grupo: no quedará ninguna copia."] : [];
}

async function tirar(archivos, vaciarGrupo) {
  const numero = abierto;
  $("limpiar").disabled = true;
  try {
    const { movidos, octetos, quedan } = await pedir(`/api/grupos/${numero}/limpiar`,
      { archivos: archivos.map((a) => a.id), vaciar: vaciarGrupo, fuera: apartados() });
    const cuantos = movidos === 1 ? "1 archivo movido" : `${movidos} archivos movidos`;
    const resto = quedan > 1 ? ` Quedan ${quedan}.` : quedan ? " Queda 1." : "";
    avisar(`${cuantos} a la papelera (${mb(octetos)}).${resto} Con Ctrl+Z vuelve${movidos === 1 ? "" : "n"}.`);
  } finally {
    // También si falló a medias: lo que se ve debe ser lo que hay.
    await cargarLista();
    if (abierto === numero) await reabrir();
  }
}

/* Supr hace lo mismo que el botón, pero siempre pregunta: es fácil pulsarla sin querer. */
document.addEventListener("keydown", (e) => {
  if (e.key !== "Delete" || e.repeat || e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey
    || hayDialogo() || document.body.dataset.arrastrando || !mostrados.length) return;
  if (e.target.closest?.("input:not([type=checkbox]), select, textarea, #calculo")) return;
  e.preventDefault();
  const archivos = losElegidos();
  if (enPanel() && !archivos.length) return;
  if (clase === "caja") avisar("De una caja no se elimina nada: lleva antes los archivos a un grupo.");
  else if (!archivos.length) avisar("Selecciona antes lo que quieras enviar a la papelera.");
  else {
    intentar(async () => {
      const pegas = loQueSePierde(archivos);
      if (await confirmarPapelera(archivos, pegas)) await tirar(archivos, pegas.length > 0);
    });
  }
});

/* Quien se queda solo en un grupo sin editar pasa a su caja, y el grupo desaparece. */
async function reabrir() {
  await abrir(abierto, true);
  if (!mostrados.length && !existe(abierto)) await abrirAlguno();
}

function trasladar(archivos, destino) {
  return intentar(async () => {
    const { grupo } = await pedir("/api/mover", {
      archivos: archivos.map((a) => a.id), grupo: destino === "nuevo" ? null : Number(destino), fuera: apartados(),
    });
    if (destino === "nuevo") await bautizar(grupo);
    else await cargarLista();
    if (archivos.length > 1) avisar(`${contar(archivos.length, tipoDe(archivos))} en «${nombreDe(grupo)}».`);
    if (abierto !== null) await abrir(abierto, true);
  });
}

/* Nombre del grupo */

function titular(nombre, cuenta) {
  $("titulo").textContent = nombre;
  $("cuenta").textContent = cuenta;
  $("edicion").hidden = true;
  $("titulo").hidden = $("cuenta").hidden = false;
  $("renombrar").hidden = $("ver-historial").hidden = abierto === null;
  prepararLimpieza();
}

$("renombrar").onclick = () => {
  $("nombre-grupo").value = $("titulo").textContent;
  for (const id of ["titulo", "cuenta", "renombrar", "ver-historial", "limpiar"]) $(id).hidden = true;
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
    // Con las carpetas activadas, también cambia la ruta de sus archivos.
    if (abierto === numero) await abrir(numero, true);
  });
};
iniciarCalculo(mostrarArchivo);
iniciarFotograma(recargar);
iniciarHistorial({
  nombre: nombreDe,
  async volver(numero) {
    await cargarLista();
    const destino = existe(numero) ? numero : abierto;
    if (destino !== abierto) {
      await abrir(destino);
      ensenar(destino);
    } else if (existe(abierto)) await reabrir();
    else await abrirAlguno();
  },
});
$("ver-historial").onclick = () => intentar(() => abrirHistorial(abierto));
for (const boton of document.querySelectorAll("[data-lente]")) boton.append(dibujar("lente"));
/* Las pistas o los compilados: de los dos, solo hay unos en la página. */
const enLista = () => [...document.querySelectorAll(":is(#carriles, #montajes) > [data-elegible]")];
iniciarSeleccion({
  todos: () => mostrados,
  aviso(cuantos) {
    anunciar(cuantos);
    prepararLimpieza();
  },
  enLista: () => enLista().map((nodo) => mostrados.find((a) => a.id === Number(nodo.dataset.elegible))),
  alExtender: ({ id }) => enLista().find((nodo) => Number(nodo.dataset.elegible) === id)
    .scrollIntoView({ block: "nearest" }),
});
recuadro($("tarjetas"), $("tarjetas"), deArchivos(() => mostrados));
recuadro($("pistas"), $("recorrido"), deArchivos(() => mostrados));
recuadro($("montajes"), $("montajes"), deArchivos(() => mostrados));
iniciarCircuito({
  moverDisco,
  async alTerminar(primera) {
    await cargarLista();
    // Al analizar, los grupos que nadie ha tocado cambian de número: el abierto puede no existir.
    if (!primera && existe(abierto)) await reabrir();
    else await abrirAlguno();
  },
});
iniciarPanel({
  abrir, alCambiar: ofrecerDestinos, alCargar: () => intentar(repasar),
  elegir: (numero, ruta) => intentar(async () => {
    await abrir(numero);
    const buscado = mostrados.find((a) => a.ruta === ruta);
    if (buscado) mostrarArchivo(buscado.id);
    enfocarTarjeta();
  }),
});
await cargarLista();
await abrirAlguno();
await abrirSiHaceFalta();
