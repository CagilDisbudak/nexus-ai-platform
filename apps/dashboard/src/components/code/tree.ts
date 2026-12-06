/** Builds a nested directory tree from flat file paths (repository snapshots and sandboxes). */

export interface TreeNode {
  name: string;
  path: string;
  type: "directory" | "file";
  children: TreeNode[];
}

function sortNodes(nodes: TreeNode[]): TreeNode[] {
  nodes.sort((a, b) =>
    a.type === b.type ? a.name.localeCompare(b.name) : a.type === "directory" ? -1 : 1,
  );
  for (const node of nodes) if (node.children.length) sortNodes(node.children);
  return nodes;
}

export function buildTree(paths: string[]): TreeNode[] {
  const root: TreeNode[] = [];
  const directories = new Map<string, TreeNode>();
  for (const path of paths) {
    const parts = path.split("/").filter(Boolean);
    let siblings = root;
    let prefix = "";
    parts.forEach((part, index) => {
      prefix = prefix ? `${prefix}/${part}` : part;
      if (index === parts.length - 1) {
        siblings.push({ name: part, path: prefix, type: "file", children: [] });
        return;
      }
      let directory = directories.get(prefix);
      if (!directory) {
        directory = { name: part, path: prefix, type: "directory", children: [] };
        directories.set(prefix, directory);
        siblings.push(directory);
      }
      siblings = directory.children;
    });
  }
  return sortNodes(root);
}

/** Directories that contain `path` (to expand the tree down to the selected file). */
export function ancestors(path: string): string[] {
  const parts = path.split("/").filter(Boolean);
  return parts.slice(0, -1).map((_, index) => parts.slice(0, index + 1).join("/"));
}
