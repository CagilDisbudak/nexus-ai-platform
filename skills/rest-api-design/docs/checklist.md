# REST API review checklist

- [ ] Resource names are plural nouns; identifiers are opaque UUIDs.
- [ ] Every error uses problem details with `type`, `title`, `status`, `detail`, `code`.
- [ ] List endpoints paginate and cap page sizes.
- [ ] Mutations validate input and return the stored representation.
- [ ] Idempotency keys protect side-effecting POST requests.
- [ ] Permissions and tenant isolation are enforced server-side.
