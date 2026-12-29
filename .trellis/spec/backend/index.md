# Backend Development Guidelines

> Best practices for backend development in this project.

---

## Overview

This directory contains guidelines for backend development. Fill in each file with your project's specific conventions.

---

## Guidelines Index

| Guide | Description | Status |
|-------|-------------|--------|
| [Directory Structure](./directory-structure.md) | Module organization and file layout | To fill |
| [Database Guidelines](./database-guidelines.md) | ORM patterns, queries, migrations | To fill |
| [Error Handling](./error-handling.md) | Error types, handling strategies | To fill |
| [Quality Guidelines](./quality-guidelines.md) | Code standards, forbidden patterns | To fill |
| [Logging Guidelines](./logging-guidelines.md) | Structured logging, log levels | To fill |
| [OpenMAIC Runtime Boundary](./openmaic-runtime-boundary.md) | Fixed snapshot, isolated startup, SDK limits, and teaching-evidence boundary | Active |
| [OpenMAIC Bridge Contract](./openmaic-bridge-contract.md) | Bridge envelope, version binding, idempotency, ordering, and recovery rules | Active |
| [OpenMAIC Scene Contract](./openmaic-scene-contract.md) | KPInput/SegmentPlan, native scene/action rules, validation and revision fallback | Active |
| [OpenMAIC Classroom Gateway](./openmaic-classroom.md) | Classroom commands/events, gate derivation, bypass/help routing, recovery and state separation | Active |
| [OpenMAIC Voice Contract](./openmaic-voice.md) | TTS/ASR request fields, metadata/recording limits, cancel/late-response idempotency and fallback | Active |
| [OpenMAIC Assessment & Hints](./openmaic-assessment.md) | Fixed four-level hints, question isolation, evidence audit, pending review and gate non-unlocking presentation | Active |
| [OpenMAIC Remediation & Replay](./openmaic-remediation.md) | Shared remediation plans, isolated async jobs, whiteboard fallback, replay and recovery | Active |
| [OpenMAIC Authoring, Review & Publication](./openmaic-authoring.md) | Durable batch jobs, leases, cost audit, review blockers, revision publication and rollback | Active |
| [OpenMAIC Question Linking](./openmaic-question-linking.md) | Immutable source question projections, teacher review, release revisions, and LangGraph submit boundary | Active |

---

## How to Fill These Guidelines

For each guideline file:

1. Document your project's **actual conventions** (not ideals)
2. Include **code examples** from your codebase
3. List **forbidden patterns** and why
4. Add **common mistakes** your team has made

The goal is to help AI assistants and new team members understand how YOUR project works.

---

**Language**: All documentation should be written in **English**.
