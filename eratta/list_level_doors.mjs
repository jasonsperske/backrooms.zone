// Prints every door of every level in maze-3d's targets.txt as JSON, using
// maze-3d's own generator. Usage: node list_level_doors.mjs <maze-3d dir> <origin>
//
// The maze setup below mirrors src/components/MazeGame.tsx; if the order of
// passes or the seed salts change there, change them here too.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const mazeDir = path.resolve(process.argv[2]);
const origin = process.argv[3];
const { build } = createRequire(path.join(mazeDir, "package.json"))("esbuild");

const entry = `
  export { MazeGenerator } from "./src/utils/mazeGenerator";
  export { makeSeededRandom } from "./src/utils/seededRandom";
  export { carveChambers } from "./src/utils/chambers";
  export { applyOpenPlan } from "./src/utils/openPlan";
  export { openArches } from "./src/utils/arches";
  export { carveRelief, guaranteeDoors } from "./src/utils/relief";
  export { applyPlan } from "./src/utils/floorplan";
  export { loosenWalls } from "./src/utils/restless";
  export { listMazeDoors } from "./src/utils/doorUtils";
  export { generateStack } from "./src/utils/stackGenerator";
  export { listStackDoors } from "./src/render/stackLayout";
  export { generateHoneycomb, listHoneycombDoors } from "./src/utils/honeycomb";
  export { DEFAULT_LEVEL_CONFIG } from "./src/types/LevelConfig";
`;
const bundle = await build({
  stdin: { contents: entry, resolveDir: mazeDir, loader: "ts" },
  bundle: true,
  write: false,
  format: "esm",
  platform: "node",
  define: { "import.meta.env": "{}" },
});
const m = await import(
  "data:text/javascript;base64," + Buffer.from(bundle.outputFiles[0].text).toString("base64")
);

const CELL_SIZE = 4;

function seedFromString(s) {
  const n = parseInt(s, 10);
  if (!isNaN(n)) return n;
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = (((h << 5) + h) ^ s.charCodeAt(i)) >>> 0;
  return h;
}

function buildMaze(config, seed, wallHeight) {
  const generator = new m.MazeGenerator(...(config.size ?? [25, 25]), seed);
  const grid = generator.generate();
  // Before anything is opened up, or it would come out somewhere else
  const start = generator.getStartPosition();
  const home = { x: Math.floor(start.x / CELL_SIZE), z: Math.floor(start.z / CELL_SIZE) };
  if (config.widerRooms) {
    const random = m.makeSeededRandom(seed ^ 0xdead);
    grid.forEach((row, x) => {
      row.forEach((cell, z) => {
        if (cell.walls.south && z < grid[0].length - 1 && random() < config.widerRoomFrequency) {
          cell.walls.south = false;
          grid[x][z + 1].walls.north = false;
        }
        if (cell.walls.east && x < grid.length - 1 && random() < config.widerRoomFrequency) {
          cell.walls.east = false;
          grid[x + 1][z].walls.west = false;
        }
      });
    });
  }
  const chambers = config.chambers
    && m.carveChambers(grid, seed ^ 0xca11, config.chambers, config.tiers && home);
  if (config.openPlan) m.applyOpenPlan(grid, seed ^ 0xb00c, config.openPlan, CELL_SIZE);
  const relief = config.tiers || config.tunnels
    ? m.carveRelief(grid, seed ^ 0x71e5, config, wallHeight, chambers, home)
    : undefined;
  const arches = config.arches ? m.openArches(grid, seed ^ 0xa5c4, config.arches, relief) : undefined;
  if (relief) m.guaranteeDoors(grid, relief, seed ^ 0xd00d, arches);
  // Rooms drawn by hand. The columns it takes out don't matter to a door.
  const plan = config.plan ? m.applyPlan(grid, seed ^ 0x9147, config.plan, [], CELL_SIZE) : undefined;
  // Takes the walls that move out of the grid, so no door is ever on one
  if (config.restless && !relief && !chambers) {
    m.loosenWalls(grid, seed ^ 0x4e57, config.restless, CELL_SIZE);
  }
  return { grid, rules: plan?.rules ?? relief?.doors };
}

const targets = fs
  .readFileSync(path.join(mazeDir, "targets.txt"), "utf-8")
  .split("\n")
  .map((l) => l.trim())
  .filter((l) => l && !l.startsWith("#"));

const rooms = targets.map((target) => {
  // "sinister/38/relativity" is level 38 with a few things changed, at an address of its own
  const sinister = target.startsWith("sinister/");
  const [level, seedName] = target.replace("sinister/", "").split("/");
  const read = (kind) => JSON.parse(fs.readFileSync(path.join(mazeDir, `public/static/${kind}/${level}.json`), "utf-8"));
  const config = { ...m.DEFAULT_LEVEL_CONFIG, ...read("level"), ...(sinister && read("sinister")) };
  const seed = seedFromString(seedName);
  const pathname = sinister ? `/${target}/` : `/level/${target}/`;
  // listMazeDoors builds its URLs from window.location.
  globalThis.window = { location: { origin, pathname } };
  let doors;
  if (config.hyperbolic) {
    // No walls to speak of, and no north. The doors say where they are themselves.
    doors = m.listHoneycombDoors(m.generateHoneycomb(seed, config.hyperbolic), seed);
  } else if (config.layers) {
    // Levels with several storeys have their own generator.
    doors = m.listStackDoors(m.generateStack(seed, config, config.layers, CELL_SIZE), seed);
  } else {
    const wallHeight = config.wallHeight ?? 3;
    const { grid, rules } = buildMaze(config, seed, wallHeight);
    doors = m.listMazeDoors(
      grid, seed, CELL_SIZE, wallHeight,
      config.doorFrequency, config.halfHeightPartitions, config.halfHeightFrequency,
      undefined, rules
    );
  }
  return {
    url: origin + pathname,
    doors: doors.map((d) => ({
      game_door_id: d.id,
      label: d.label ?? `${d.direction} wall, cell (${d.cell.x}, ${d.cell.z})`,
      dest_url: d.dest_url,
    })),
  };
});

console.log(JSON.stringify(rooms, null, 1));
