// AI contribution: 50% or more AI-generated
import {
  Alert,
  Button,
  Paper,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { Link } from "react-router-dom";
import { useWorkspaceSettings } from "./state/useWorkspaceSettings";
type Settings = ReturnType<typeof useWorkspaceSettings>;

function WorkspaceLoadFeedback({ query }: { query: Settings["query"] }) {
  return (
    <>
      {query.isPending && (
        <Typography role="status">Loading workspace settings…</Typography>
      )}
      {query.isError && (
        <Alert
          severity="error"
          action={<Button onClick={() => void query.refetch()}>Retry</Button>}
        >
          {query.error.message}
        </Alert>
      )}
    </>
  );
}
function WorkspaceFolderInput({ settings }: { settings: Settings }) {
  const { path, mutation, picker, disabled, changePath } = settings;
  return (
    <>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={1}
        sx={{ alignItems: { sm: "flex-start" } }}
      >
        <TextField
          label="Workspace root folder"
          fullWidth
          value={path}
          disabled={disabled}
          onChange={(event) => {
            changePath(event.target.value);
          }}
          slotProps={{ htmlInput: { maxLength: 4096 } }}
          helperText="Confirm a folder in File Explorer to save automatically, or enter a path and press Enter."
        />
        <Button
          variant="outlined"
          disabled={disabled}
          onClick={() => picker.mutate(path.trim() || null)}
          sx={{ flexShrink: 0, minHeight: 56 }}
        >
          {picker.isPending
            ? "Choosing folder…"
            : mutation.isPending
              ? "Saving…"
              : "Browse…"}
        </Button>
      </Stack>
    </>
  );
}
function WorkspaceHelp({ settings }: { settings: Settings }) {
  const { source, mutation, savingOrPicking } = settings;
  return (
    <>
      <Typography variant="body2">
        Browse opens File Explorer on this Windows computer. For a remote API,
        enter a permitted folder path available on that computer.
      </Typography>
      <Typography variant="body2">
        Each pipeline reads from &lt;workspace root&gt;/&lt;project
        name&gt;/&lt;pipeline name&gt;/inputs. Use a Resource Ref such as
        inputs/readings.json in the source block.
      </Typography>
      <Stack direction="row" spacing={1} sx={{ flexWrap: "wrap", gap: 1 }}>
        {source === "application" && (
          <Button
            disabled={savingOrPicking}
            onClick={() => mutation.mutate(null)}
          >
            Use environment setting
          </Button>
        )}
      </Stack>
    </>
  );
}
function WorkspaceSaveError({ settings }: { settings: Settings }) {
  const { mutation, savingOrPicking, path } = settings;
  return (
    <>
      {mutation.isError && (
        <Alert
          severity="error"
          action={
            <Button
              disabled={savingOrPicking}
              onClick={() => mutation.mutate(path)}
            >
              Retry save
            </Button>
          }
        >
          {mutation.error.message} The previous workspace remains active. This
          path has not been saved.
        </Alert>
      )}
    </>
  );
}
function WorkspaceRefreshWarning({ refreshError }: { refreshError: boolean }) {
  return (
    <>
      {refreshError && (
        <Alert
          severity="warning"
          action={
            <Button component={Link} to="/projects">
              Open projects
            </Button>
          }
        >
          Workspace saved. Project lists could not be refreshed; open Projects
          to retry.
        </Alert>
      )}
    </>
  );
}
function WorkspaceSuccess({ settings }: { settings: Settings }) {
  const { mutation, refreshError } = settings;
  return (
    <>
      {mutation.isSuccess && (
        <Alert severity="success">
          {mutation.data.root_path
            ? refreshError
              ? "Workspace saved."
              : "Workspace saved. Available projects and pipelines have been reloaded."
            : "App setting removed. No environment root is configured."}
        </Alert>
      )}
    </>
  );
}
function WorkspaceForm({ settings }: { settings: Settings }) {
  const { mutation, picker, refreshError, submit } = settings;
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
          Current workspace configuration
        </Typography>
        <WorkspaceFolderInput settings={settings} />
        {picker.isError && (
          <Alert severity="error">{picker.error.message}</Alert>
        )}
        <WorkspaceHelp settings={settings} />
        <WorkspaceSaveError settings={settings} />
        {mutation.isPending && (
          <Typography role="status">Saving workspace…</Typography>
        )}
        <WorkspaceRefreshWarning refreshError={refreshError} />
        <WorkspaceSuccess settings={settings} />
      </Stack>
    </Paper>
  );
}
export function WorkspaceSettings() {
  const settings = useWorkspaceSettings();
  return (
    <Stack spacing={3}>
      <Typography variant="h1" component="h1">
        Settings
      </Typography>
      <WorkspaceLoadFeedback query={settings.query} />
      <WorkspaceForm settings={settings} />
      {settings.projectId && (
        <Button component={Link} to={`/projects/${settings.projectId}/builder`}>
          Return to project builder
        </Button>
      )}
    </Stack>
  );
}
