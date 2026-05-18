# Coala — AI Travel Planning System

Coala is an AI-powered travel planning system for creating personalized trips through a conversational interface.

It is designed as an AI orchestration platform, not just a chatbot.

AI is responsible for:

- understanding user intent,
- reasoning about travel decisions,
- selecting tools,
- combining external API data,
- generating personalized itineraries.

External APIs remain the source of truth for:

- flights,
- hotels,
- prices,
- availability,
- travel-related data.

## Core Philosophy

LLMs should not invent flight prices, hotel availability, schedules, or travel offers.

The model should act as a reasoning and orchestration layer, while external APIs provide verified travel data.

This approach makes the system:

- more reliable,
- more scalable,
- production-ready,
- easier to maintain.

## High-Level Architecture

```text
User
	↓
Frontend Chat UI (Next.js)
	↓
Backend API (FastAPI)
	↓
AI Orchestrator
	↓
External Tools / APIs
		├── Flights API
		├── Hotels API
		├── Places API
		├── Weather API
		└── Maps API
```

## Repository Structure

```text
/coala-trip-planner
	/frontend
	/backend
```

The monorepo approach is intentional. It keeps local development simple, makes deployment easier, and gives the project a clean structure from the start.

## Tech Stack

### Frontend

- Next.js
- TypeScript
- Tailwind CSS
- shadcn/ui
- Zustand
- TanStack Query

### Backend

- FastAPI
- Python
- SQLAlchemy
- Pydantic

### Database

- PostgreSQL
- JSONB for flexible AI and travel state

### AI Layer

- OpenAI API
- function calling / tool calling
- custom orchestration layer

### External APIs

- Amadeus API

### PDF Generation

- WeasyPrint

### Infrastructure

- Docker
- Docker Compose

### Deployment

- Frontend: Vercel
- Backend: Railway or Render
- Database: PostgreSQL on Railway or Supabase

## What Coala Does

### MVP Features

- Conversational travel planning
- Real flight search using Amadeus API
- Real hotel search using external APIs
- AI-generated day-by-day itineraries
- PDF export of travel plans

### Planned Output Example

Day 1:

- Arrival in Tokyo
- Hotel check-in
- Evening walk in Shibuya

Day 2:

- Senso-ji Temple
- Akihabara
- Ramen restaurant

### Future Features

- Smart budget optimization
- Geographic optimization of attractions
- Collaborative trips
- AI travel memory
- Voice assistant

## Frontend Architecture

### Responsibilities

- chat UI,
- itinerary display,
- flights and hotels display,
- trip management,
- authentication UI,
- PDF export interactions.

### Planned Frontend Structure

```text
/frontend
	/app
	/components
	/features
	/hooks
	/services
	/store
	/types
```

### UX Direction

The frontend should feel like a modern AI workspace:

- streaming responses,
- markdown rendering,
- conversational trip planning,
- polished chat interactions,
- responsive design,
- clean presentation of structured travel data.

## Backend Architecture

### Responsibilities

- OpenAI communication,
- AI orchestration,
- tool execution,
- database operations,
- external API integration,
- PDF generation,
- authentication.

### Planned Backend Structure

```text
/backend
	/app
		/api
		/services
		/agents
		/tools
		/models
		/schemas
		/db
```

## AI System Design

Coala should not rely on a simple `openai.chat(...)` call and expect the model to handle everything automatically.

Instead, it should use structured orchestration and tool calling.

### AI Orchestrator Concept

```python
class TravelAgent:
		async def process_message(self):
				# analyze user intent
				# update structured travel state
				# choose tools
				# fetch external data
				# generate response
```

### Structured Travel State

Instead of depending only on raw conversation history, Coala maintains structured travel state.

Example:

```json
{
  "destination": "Japan",
  "duration_days": 10,
  "budget": 5000,
  "departure_airport": "Warsaw",
  "travel_style": "anime",
  "preferences": ["food", "nature", "shopping"]
}
```

This improves:

- AI stability,
- reasoning quality,
- debugging,
- token efficiency,
- scalability.

### Tool Calling System

The model should have access to tools such as:

- `search_flights()`
- `search_hotels()`
- `search_places()`
- `generate_itinerary()`
- `generate_pdf()`

The model decides:

- which tools to use,
- when to use them,
- how to combine their outputs.

## Database Design

### Planned Tables

#### users

- `id`
- `email`
- `password_hash`
- `created_at`

#### trips

- `id`
- `user_id`
- `travel_state` JSONB
- `created_at`

#### messages

- `id`
- `trip_id`
- `role`
- `content`
- `timestamp`

#### itineraries

- `id`
- `trip_id`
- `day_number`
- `activities`

### Why PostgreSQL

Coala contains strong relationships, user ownership, trip history, and structured entities. PostgreSQL fits this better than a document-only database.

JSONB provides flexibility for AI and travel state while keeping the relational benefits of PostgreSQL.

## Infrastructure

### Local Development

The project is intended to run with Docker and Docker Compose.

```bash
docker compose up
```

Expected containers:

- frontend,
- backend,
- PostgreSQL.

### Deployment Strategy

- Frontend on Vercel
- Backend on Railway or Render
- PostgreSQL on Railway or Supabase

### Why Not Kubernetes Yet

Kubernetes is unnecessary at the MVP stage.

Docker and Docker Compose are enough for:

- development,
- portfolio-level work,
- MVP deployment,
- early production.

Kubernetes can be considered later if the system grows significantly.

## Development Roadmap

### Phase 1

- frontend foundation,
- backend foundation,
- database setup.

### Phase 2

- OpenAI integration,
- chat system,
- streaming responses.

### Phase 3

- structured travel state,
- tool calling system.

### Phase 4

- Amadeus API integration,
- flight and hotel search.

### Phase 5

- itinerary generation,
- recommendation system.

### Phase 6

- PDF export.

### Phase 7

- authentication,
- trip saving,
- user dashboard.

### Phase 8

- deployment,
- monitoring,
- production improvements.

## Project Mindset

Coala is not "just an AI chatbot".

It is an AI travel planning system where:

- AI handles reasoning,
- APIs provide truth,
- backend orchestrates tools,
- frontend delivers the experience.

That mindset drives the entire architecture and implementation strategy.

## Status

The repository is currently at the specification and foundation stage.

This README documents the intended architecture, product direction, and MVP roadmap so implementation can stay aligned with the core design.
