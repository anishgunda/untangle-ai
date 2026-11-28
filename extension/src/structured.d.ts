import type {Observation} from "./page.js";
export function inspectProvider(origin:string, command:{id:string;tool:string}):Promise<Observation & {nextUrl?:string; observation_id?:string;reason?:string}>;
