// AI contribution: 50% or more AI-generated
import {
  Alert,
  Button,
  CircularProgress,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { Link } from "react-router-dom";
import type { Project } from "./api/projects";
import { selectedProject } from "./state/projectSelection";
import { useProjectCreation, useProjectList } from "./state/useProjects";
type Creation = ReturnType<typeof useProjectCreation>;
type List = ReturnType<typeof useProjectList>;

function ProjectNameField({ form }: { form: Creation }) {
  const { name, creation, attempted, valid, changeName } = form;
  return (
    <TextField
      label="Project name"
      value={name}
      disabled={creation.isPending}
      onChange={(event) => {
        changeName(event.target.value);
      }}
      error={attempted && !valid}
      helperText={
        attempted && !valid
          ? "Enter a name of 1–128 characters without control characters."
          : "Up to 128 characters."
      }
    />
  );
}
function CreateProjectForm() {
  const form = useProjectCreation();
  const { creation, submit } = form;
  return (
    <Paper variant="outlined" sx={{ p: 3 }}>
      <Stack
        component="form"
        spacing={2}
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Typography component="h2" variant="h2">
          Create a project
        </Typography>
        <ProjectNameField form={form} />
        {creation.isError && (
          <Alert severity="error">{creation.error.message}</Alert>
        )}
        <Button type="submit" variant="contained" disabled={creation.isPending}>
          {creation.isPending ? "Creating project…" : "Create project"}
        </Button>
      </Stack>
    </Paper>
  );
}
function ProjectListFeedback({ projects }: { projects: List["projects"] }) {
  return (
    <>
      {projects.isPending && (
        <Stack direction="row" spacing={2} role="status">
          <CircularProgress size={20} />
          <Typography>Loading projects…</Typography>
        </Stack>
      )}
      {projects.isError && (
        <Alert
          severity="warning"
          action={
            <Button
              color="inherit"
              disabled={projects.isFetching}
              onClick={() => void projects.refetch()}
            >
              Retry
            </Button>
          }
        >
          {projects.error.message}
        </Alert>
      )}
    </>
  );
}
function ProjectCard({ project }: { project: Project }) {
  return (
    <Paper component="li" variant="outlined" sx={{ p: 3 }}>
      <Stack spacing={1}>
        <Typography
          component="h3"
          variant="h2"
          sx={{ overflowWrap: "anywhere" }}
        >
          {project.name}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          Created {new Date(project.created_at).toLocaleString()}
        </Typography>
        <Button
          component={Link}
          to={`/projects/${project.id}/builder`}
          sx={{ overflowWrap: "anywhere", whiteSpace: "normal" }}
        >
          Open {project.name}
        </Button>
      </Stack>
    </Paper>
  );
}
function SavedProjects({ list }: { list: List }) {
  const { projects, offset } = list;
  return (
    <>
      {projects.data && (
        <Stack spacing={2}>
          <Typography component="h2" variant="h2">
            Saved projects
          </Typography>
          {projects.data.items.length === 0 && (
            <Typography>
              {offset === 0
                ? "No projects yet. Create your first project above."
                : "No projects on this page."}
            </Typography>
          )}
          <Stack component="ul" spacing={2} sx={{ listStyle: "none", p: 0 }}>
            {projects.data.items.map((project) => (
              <ProjectCard key={project.id} project={project} />
            ))}
          </Stack>
        </Stack>
      )}
    </>
  );
}
function ProjectPagination({ list }: { list: List }) {
  const { projects, offset, setOffset } = list;
  return (
    <Stack direction="row" spacing={2}>
      <Button
        disabled={offset === 0 || projects.isFetching}
        onClick={() => setOffset(Math.max(0, offset - 20))}
      >
        Previous page
      </Button>
      <Button
        disabled={
          !projects.data ||
          offset + 20 >= projects.data.total ||
          projects.isFetching
        }
        onClick={() => setOffset(offset + 20)}
      >
        Next page
      </Button>
    </Stack>
  );
}
export function Projects() {
  const list = useProjectList();
  const lastProject = selectedProject();
  return (
    <Stack spacing={3}>
      <Typography component="h1" variant="h1">
        Projects
      </Typography>
      <Typography color="text.secondary">
        Create and reopen your local pipeline work.
      </Typography>
      {lastProject && (
        <Button component={Link} to={`/projects/${lastProject}/builder`}>
          Resume last project
        </Button>
      )}
      <CreateProjectForm />
      <ProjectListFeedback projects={list.projects} />
      <SavedProjects list={list} />
      <ProjectPagination list={list} />
    </Stack>
  );
}
