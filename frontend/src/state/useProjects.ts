// AI contribution: 50% or more AI-generated
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { createProject, getProjects } from "../api/projects";
import { useEditorStore } from "./editor";

function isControlCharacter(char: string) {
  const code = char.codePointAt(0)!;
  return code < 32 || (code >= 127 && code <= 159);
}
export function validProjectName(name: string) {
  const normalized = name.trim();
  return (
    normalized.length > 0 &&
    [...normalized].length <= 128 &&
    !Array.from(name).some(isControlCharacter)
  );
}
export function useProjectCreation() {
  const [name, setName] = useState("");
  const [attempted, setAttempted] = useState(false);
  const navigate = useNavigate();
  const client = useQueryClient();
  const creation = useMutation({
    mutationFn: createProject,
    onSuccess: (project) => {
      void client.invalidateQueries({ queryKey: ["projects"] });
      navigate(`/projects/${project.id}/builder`);
    },
  });
  const valid = validProjectName(name);
  function submit() {
    setAttempted(true);
    if (valid && !creation.isPending) creation.mutate(name.trim());
  }
  function changeName(value: string) {
    setName(value);
    creation.reset();
  }
  return { name, attempted, valid, creation, submit, changeName };
}
export function useProjectList() {
  const workspaceKey = useEditorStore((s) => s.workspaceKey);
  const [offset, setOffset] = useState(0);
  const projects = useQuery({
    queryKey: ["projects", workspaceKey, offset],
    queryFn: ({ signal }) => getProjects(offset, signal),
    retry: false,
    refetchOnWindowFocus: false,
  });
  return { projects, offset, setOffset };
}
