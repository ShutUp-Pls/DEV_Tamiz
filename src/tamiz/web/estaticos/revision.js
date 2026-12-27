import { arrastrable } from "./arrastre.js";
import { botonCalculo, iniciarCalculo } from "./calculo.js";
import { abrirCompilados, cerrarCompilados, enfocarUso } from "./compilados.js";
import { $, alDobleClic, avisar, cifrasDeImagen, contar, crear, equis, insignias, intentar, mb, ocultarGlobo,
  ordenar, pedir, pedirConAvance, recolocar, reflejable, reflejar, tipoDe } from "./comun.js";
import { bloquear } from "./espera.js";
import { iniciarFotograma } from "./fotograma.js";
import { abrirAlguno, bautizar, cargarLista, ensenar, existe, hayCarpetas, iniciarPanel, marcarAbierto,
  nombreDe } from "./panel.js";
import { botonParecidos } from "./parecidos.js";
import { abrirPistas, cerrarPistas, mostrarPista, refrescarCifras } from "./pistas.js";
import { ofrecerDestinos } from "./recortes.js";
import { anunciar, conservarElegidos, deArchivos, elegible, elegirSolo, iniciarSeleccion, recuadro, vaciar } from "./seleccion.js";
import { abrirVisor, cerrarVisor, enfocarTarjeta, mostrarImagen, refrescarVisor,
  reordenarVisor } from "./visor.js";
import "./barras.js";

const MUCHAS = 200;

let abierto = null;
let mostrados = [];
let tipo = null;
let enEspera = false;
let fiable = true;
let supragrupo = false;
/* Cuántos grupos contiene. */
let dentro = 0;
// Cómo ha colocado las tarjetas quien compara: ids por grupo, hasta recargar la página.
const colocados = new Map();

/* Grupo abierto. Con `mantener` siguen el punto de reproducción, la página y el desplazamiento. */

async function abrir(numero, mantener = false) {
  abierto = numero;
  marcarAbierto(numero);
  const respuesta = await pedir(`/api/grupos/${numero}`);
  if (abierto !== numero) return; // Se eligió otro mientras tanto.
  const { nombre, archivos, pistas, compilados } = respuesta;
  ({ tipo, enEspera, fiable, supragrupo, dentro } = respuesta);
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
  $("rejilla").classList.toggle("muchas", tarjetas.length > MUCHAS);
  $("rejilla").replaceChildren(...tarjetas);
  $("tarjetas").scrollTop = altura;
  if (!mantener) vaciar();
  const acciones = { decidir, trasladar, abrirFuera, irA, irAUso, crearClips, quitarPartes };
  if (deVideo) abrirPistas(numero, pistas, mostrados, acciones, mantener);
  else cerrarPistas();
  if (deCompilados) abrirCompilados(compilados, mostrados, acciones, mantener);
  else cerrarCompilados();
  if (deImagen) abrirVisor(mostrados, tarjetas, acciones);
  else cerrarVisor();
  conservarElegidos(mostrados);
}

function invitacion() {
  if (tipo === "compilado") {
    return "Aquí llegan solos los compilados que reconoce el análisis. Si se le escapa alguno, arrástralo hasta este grupo.";
  }
  if (enEspera) {
    const quienes = tipo === "video" ? "solos los videos que no son de ningún grupo y puedes apartar otros"
      : "solas las imágenes que no son de ningún grupo y puedes apartar otras";
    return `Aquí llegan ${quienes}: arrastra lo que quieras hasta aquí. Se ven sus medidas, pero no compiten ni se descartan.`;
  }
  if (supragrupo && dentro) {
    return `Este supragrupo no tiene archivos en su raíz: solo ${dentro === 1 ? "el grupo que contiene" : `los ${dentro} grupos que contiene`}. Si arrastras archivos hasta su bloque, se verán y se compararán aquí, sin contar con los de esos grupos.`;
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

/* Una copia del video sin esos intervalos. Devuelve si se ha creado. */
function quitarPartes(archivo, intervalos) {
  return intentar(async () => {
    const { rutas } = await bloquear("Creando una copia sin lo seleccionado", async (avanzar) => {
      const hecho = await pedirConAvance("/api/clips", { archivo: archivo.id, intervalos, quitar: true },
        ({ parte }) => avanzar(parte, "Uniendo lo que queda"));
      await recargar();
      return hecho;
    });
    avisar(`El video sin lo seleccionado está en «Videos en espera»: ${rutas[0]}`);
  });
}

/* Hay un archivo nuevo, que puede ser justo lo que le faltaba al compilado que se está viendo. */
async function recargar() {
  await cargarLista();
  await abrir(abierto, true);
}

/* Rehace los símbolos y las notas de los grupos que han cambiado, con lo que hay ahora en cada uno. */
$("reevaluar").onclick = () => intentar(async () => {
  const { evaluados, fallidos } = await bloquear("Volviendo a evaluar los grupos", async (avanzar) => {
    const hecho = await pedirConAvance("/api/reevaluar", {},
      ({ parte, van, total }) => { if (total) avanzar(parte, `${van} de ${total} archivos`); });
    await cargarLista();
    if (abierto !== null) await abrir(abierto, true);
    return hecho;
  });
  const cuantos = evaluados === 1 ? "1 grupo evaluado de nuevo." : `${evaluados} grupos evaluados de nuevo.`;
  if (fallidos.length) avisar(`${cuantos} No se pudo con ${fallidos.join(", ")}: vuelve a analizar el dataset.`);
  else avisar(evaluados ? cuantos : "Todo estaba al día: ningún grupo ha cambiado desde la última evaluación.");
});

/* Lleva los supragrupos al disco, o devuelve cada archivo a donde estaba. */
$("carpetas").onclick = () => intentar(async () => {
  const aplicar = !hayCarpetas();
  const titulo = aplicar ? "Llevando los archivos a sus carpetas" : "Devolviendo los archivos a su sitio";
  const { movidos, fallidos } = await bloquear(titulo, async (avanzar) => {
    const hecho = await pedirConAvance("/api/carpetas", { aplicar },
      ({ parte, van, total }) => avanzar(parte, `${van} de ${total} archivos`));
    await recargar();
    return hecho;
  });
  const cuantos = movidos === 1 ? "1 archivo" : `${movidos} archivos`;
  const hecho = aplicar ? (movidos ? `${cuantos} en las carpetas de sus supragrupos.`
    : "Activado: los supragrupos serán carpetas en cuanto tengan archivos.")
    : movidos ? `${cuantos} de vuelta en su sitio. Los supragrupos siguen aquí.` : "Los supragrupos solo existen aquí.";
  avisar(fallidos.length ? `${hecho} No se ha podido con ${fallidos.length}: ${fallidos[0]}` : hecho);
});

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
    crear("div", { className: "controles" }, botonCalculo(a), equis(a, decidir)),
    botonParecidos(a),
    crear("div", { className: "cuerpo" },
      crear("span", { className: "ruta", textContent: a.ruta }),
      crear("span", { className: "datos cifras" }, ...cifrasDeImagen(a)),
      crear("span", { className: "datos", textContent: a.motivo }))), a);
  nodo.title = "Doble clic o Enter para abrirla en tu visor de imágenes";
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

async function decidir(descartar, conservar) {
  const ids = (archivos) => archivos.map((a) => a.id);
  const { rehechos } = await pedir("/api/decidir", { descartar: ids(descartar), conservar: ids(conservar) });
  for (const a of descartar) a.descartado = true;
  for (const a of conservar) a.descartado = false;
  [...descartar, ...conservar].forEach(reflejar);
  prepararLimpieza();
  // Sin esperar: mientras se comparan de nuevo se puede seguir marcando.
  intentar(() => compararDeNuevo(rehechos));
}

let comparacion = 0;
/* Lo marcado no compite: al cambiar, cambia también quién es el mayor y el menor de los que quedan. */
async function compararDeNuevo(rehechos) {
  if (rehechos.length) {
    // Estaba desactualizado: además de los colores, han cambiado las pistas y la nota.
    await cargarLista();
    await abrir(abierto, true);
    return;
  }
  if (tipo === "compilado") return;
  comparacion += 1;
  const [numero, turno] = [abierto, comparacion];
  const nuevo = await pedir(`/api/grupos/${numero}`);
  // Se ha abierto otro o se ha vuelto a marcar: esta respuesta ya es vieja.
  if (abierto !== numero || turno !== comparacion) return;
  const cifras = new Map(nuevo.archivos.map((a) => [a.id, a.cifras]));
  ocultarGlobo();
  for (const a of mostrados) a.cifras = cifras.get(a.id) ?? a.cifras;
  for (const nodo of $("rejilla").children) {
    const archivo = mostrados.find((a) => a.id === Number(nodo.dataset.refleja));
    nodo.querySelector(".cifras").replaceChildren(...cifrasDeImagen(archivo));
  }
  refrescarCifras();
  refrescarVisor();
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
  // Sin ninguna sugerida, marcaría todo el grupo.
  const coincide = mostrados.every((a) => a.descartado !== a.sugerido);
  $("marcar").disabled = !fiable || coincide || !mostrados.some((a) => a.sugerido);
  if (deCompilados) $("marcar").disabled = coincide || mostrados.every((a) => a.sugerido);
  $("marcar").title = deCompilados ? "Marca los que ya están enteros en otros archivos"
    : fiable ? "Marca todo el grupo menos lo que lleva algún símbolo, que es lo que se sugiere conservar"
    : "Ya no está alguna copia señalada por la que sobraban otras. Actualiza el grupo con ↻ o vuelve a analizar.";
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
    : `${incompletos === 1 ? "Un compilado marcado tiene" : `${incompletos} compilados marcados tienen`} partes que no están en ningún otro archivo y se perderían. ¿Continuar?`;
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

/* Quien se queda solo en un grupo sin editar pasa a estar en espera, y el grupo desaparece. */
async function reabrir() {
  await abrir(abierto, true);
  if (!mostrados.length && !existe(abierto)) await abrirAlguno();
}

function trasladar(archivos, destino) {
  return intentar(async () => {
    const { grupo } = await pedir("/api/mover", {
      archivos: archivos.map((a) => a.id), grupo: destino === "nuevo" ? null : Number(destino),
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
    // Con las carpetas activadas, también cambia la ruta de sus archivos.
    if (abierto === numero) await abrir(numero, true);
  });
};
iniciarCalculo(mostrarArchivo);
iniciarFotograma(recargar);
/* Las pistas o los compilados: de los dos, solo hay unos en la página. */
const enLista = () => [...document.querySelectorAll(":is(#carriles, #montajes) > [data-elegible]")];
iniciarSeleccion({
  todos: () => mostrados, aviso: anunciar,
  enLista: () => enLista().map((nodo) => mostrados.find((a) => a.id === Number(nodo.dataset.elegible))),
  alExtender: ({ id }) => enLista().find((nodo) => Number(nodo.dataset.elegible) === id)
    .scrollIntoView({ block: "nearest" }),
});
recuadro($("tarjetas"), $("tarjetas"), deArchivos(() => mostrados));
recuadro($("pistas"), $("recorrido"), deArchivos(() => mostrados));
recuadro($("montajes"), $("montajes"), deArchivos(() => mostrados));
iniciarPanel({
  abrir, alCambiar: ofrecerDestinos,
  elegir: (numero, ruta) => intentar(async () => {
    await abrir(numero);
    const buscado = mostrados.find((a) => a.ruta === ruta);
    if (buscado) mostrarArchivo(buscado.id);
    enfocarTarjeta();
  }),
});
await cargarLista();
await abrirAlguno();
