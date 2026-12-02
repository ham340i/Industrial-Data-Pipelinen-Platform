// AI contribution: 50% or more AI-generated
import { createContext } from "react";
import type { BlockMetadata } from "../api/blocks";
import type { Diagnostic } from "../api/validation";
export const Catalog = createContext<BlockMetadata[]>([]);
export const NodeProblems = createContext<Map<string, Diagnostic[]>>(new Map());
export const StaleDiagnostics = createContext(false);
