/* Buscar un grupo por lo que se recuerde de él: su número, un trozo de su nombre, aunque esté mal
   escrito, o el nombre de un archivo que tenga dentro. */

export const MAXIMO = 100;
const LETRAS_PARA_UN_FALLO = 4;
const LETRAS_PARA_DOS_FALLOS = 7;

/* Sin tildes, mayúsculas ni signos. */
const llano = (texto) => texto.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()
  .replace(/[^\p{L}\p{N}]+/gu, " ").trim();

/* Se prepara una vez por grupo: con cada tecla se recorren todos. */
const preparados = new WeakMap();
function preparar(g) {
  if (!preparados.has(g)) {
    const nombre = llano(g.nombre);
    preparados.set(g, { nombre, palabras: nombre.split(" "), rutas: g.rutas.map(llano) });
  }
  return preparados.get(g);
}

/* Los grupos que encajan, primero los que mejor. Cada uno, con el archivo por el que ha salido si no
   es por su número ni por su nombre. */
export function buscarGrupos(grupos, texto) {
  const consulta = llano(texto);
  if (!consulta) return [];
  const numero = consulta.match(/^(?:grupo )?(\d+)$/)?.[1];
  const partes = consulta.split(" ");
  return grupos.map((grupo) => ({ grupo, ...valorar(grupo, consulta, partes, numero) }))
    .filter((r) => r.puesto !== null)
    .sort((a, b) => a.puesto - b.puesto || a.grupo.grupo - b.grupo.grupo)
    .slice(0, MAXIMO);
}

function valorar(g, consulta, partes, numero) {
  const { nombre, palabras, rutas } = preparar(g);
  if (numero && g.grupo === Number(numero)) return { puesto: 0 };
  if (nombre === consulta) return { puesto: 1 };
  if (nombre.startsWith(`${consulta} `)) return { puesto: 2 };
  if (partes.every((p) => palabras.includes(p))) return { puesto: 3 };
  if (numero && g.grupo > 0 && String(g.grupo).startsWith(numero)) return { puesto: 4 };
  if (partes.every((p) => palabras.some((x) => x.startsWith(p)))) return { puesto: 5 };
  if (partes.every((p) => nombre.includes(p))) return { puesto: 6 };
  // En un número, una cifra cambiada es otro grupo y no una errata.
  if (partes.every((p) => palabras.some((x) => (/\d/.test(p) ? x === p : seParece(p, x))))) return { puesto: 7 };
  const i = rutas.findIndex((r) => partes.every((p) => r.includes(p)));
  return i < 0 ? { puesto: null } : { puesto: 8, archivo: g.rutas[i] };
}

/* ¿Es la misma palabra, o su principio, con alguna letra de más, de menos, cambiada o traspuesta? */
function seParece(escrita, palabra) {
  const fallos = escrita.length >= LETRAS_PARA_DOS_FALLOS ? 2 : escrita.length >= LETRAS_PARA_UN_FALLO ? 1 : 0;
  if (!fallos) return palabra.startsWith(escrita);
  let [antes, fila] = [[], Array.from({ length: palabra.length + 1 }, (_, j) => j)];
  for (let i = 1; i <= escrita.length; i += 1) {
    const nueva = [i];
    for (let j = 1; j <= palabra.length; j += 1) {
      const igual = escrita[i - 1] === palabra[j - 1];
      nueva[j] = Math.min(fila[j] + 1, nueva[j - 1] + 1, fila[j - 1] + (igual ? 0 : 1));
      if (escrita[i - 1] === palabra[j - 2] && escrita[i - 2] === palabra[j - 1]) {
        nueva[j] = Math.min(nueva[j], antes[j - 2] + 1);
      }
    }
    [antes, fila] = [fila, nueva];
  }
  // El resto de la palabra puede faltar: se está escribiendo.
  return Math.min(...fila) <= fallos;
}
