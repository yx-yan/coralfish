# ADR 0006: Hand-written shadcn-style primitives instead of the shadcn/ui CLI

- Status: Accepted
- Date: 2026-12-04

## Decision

The UI uses React 19, Vite, Tailwind CSS v4 and Lucide icons. Instead of running the shadcn/ui
generator, the few primitives we need (button, badge, input/select/textarea, page section) are
written by hand in `frontend/src/components/ui/` following the same conventions (Tailwind classes,
`cn()` helper with `clsx` + `tailwind-merge`, variants as props).

## Why

The app needs about five primitives and no Radix-level widgets yet. Generated components would add
dependencies and code we don't use. If dialogs, popovers or comboboxes with full keyboard support
are needed later, adding shadcn/ui components alongside these is straightforward.
