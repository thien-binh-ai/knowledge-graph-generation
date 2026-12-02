"""The background worker (D7): delivers outbox events to the policy handlers P1–P14. Loads all models."""

import logging
import threading
import time
from dataclasses import dataclass

from sqlalchemy import Engine, create_engine, text

from kg.construction.application.cancel_batch import cancel_batch
from kg.construction.application.generate_drafts import generate_drafts
from kg.construction.application.propose_prompt import propose_next_waiting, propose_prompt
from kg.construction.application.revise_edge_draft import revise_edge_draft
from kg.construction.application.revise_node_draft import revise_node_draft
from kg.construction.application.run_regression import run_regression
from kg.construction.application.settle_batch import settle_batch
from kg.construction.application.start_batch import start_batch
from kg.construction.application.verify_edge_draft import (
    endpoint_discarded, endpoints_committed, review_edge_draft, verify_edge_draft,
)
from kg.construction.application.verify_node_draft import verify_node_draft
from kg.construction.infrastructure.sql_repositories import SqlConstructionUnitOfWork
from kg.graph.application.commit_node import commit_node, reconcile_relations
from kg.graph.application.link_relation import link_relation
from kg.graph.application.remove_provenance import remove_provenance, retire_relations_of
from kg.graph.infrastructure.sql_repositories import SqlGraphUnitOfWork
from kg.graph.public import GraphQueries, build_communities
from kg.intake.application.parse_document import parse_document
from kg.intake.application.track_batch import mark_building, mark_built
from kg.intake.infrastructure.parser import parse
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.intake.public import IntakeQueries
from kg.mapping.application.map_input import map_input, warm_up
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.shared import outbox, settings

log = logging.getLogger("kg.worker")


@dataclass
class Agents:
    embedder: object
    generator: object  # Agent 1
    critic: object  # Agent 2
    judge: object  # merge confirmation (A4)
    extractor: object  # Agent 3 signals
    ocr: object = None  # scanned PDF pages only; None: such a page yields no passage
    community_llm: object = None  # writes community summaries for global search; None: not rebuilt


def handlers(engine: Engine, a: Agents) -> dict[str, list]:
    intake, graph = IntakeQueries(engine), GraphQueries(engine)

    def document_text(document_id: str, version: int) -> list[dict]:  # the judge reads the document's own words
        return intake.passages(document_id, version)
    iu = lambda: SqlIntakeUnitOfWork(engine)  # noqa: E731
    cu = lambda: SqlConstructionUnitOfWork(engine)  # noqa: E731
    gu = lambda: SqlGraphUnitOfWork(engine, a.embedder.model_name)  # noqa: E731

    def parse_(e): parse_document(iu(), lambda doc_id, content: parse(doc_id, content, a.ocr), a.embedder,
                                  e["document_id"])
    def start(e): start_batch(cu(), intake, e["document_id"], e["version"], e["passage_ids"])  # P1, P2
    def remove(e): remove_provenance(gu(), a.embedder, e["passage_ids"])  # P3
    def building(e): mark_building(iu(), e["document_id"], e["version"])
    def generate(e): generate_drafts(cu(), intake, graph, a.embedder, a.generator, e["batch_id"])
    def verify(e): verify_node_draft(cu(), a.critic, e["draft_id"], e["attempt"], graph)  # P4; graph: name cache
    def revise(e): revise_node_draft(cu(), intake, a.generator, e["draft_id"])  # P5
    def commit(e): commit_node(gu(), a.embedder, a.judge, e, document_text)  # P6
    def settle(e): settle_batch(cu(), e["batch_id"])  # P11
    def committed(e): e.get("draft_id") and endpoints_committed(cu(), e["draft_id"], e["node_id"])  # P7
    def discarded(e): endpoint_discarded(cu(), e["draft_id"])  # P7
    def verify_edge(e): verify_edge_draft(cu(), graph, intake, a.critic, e["edge_id"], e["attempt"])
    def review_edge(e): review_edge_draft(cu(), graph, intake, a.embedder, a.critic, a.generator, e["edge_id"],
                                          e["attempt"])  # phase 5
    def revise_edge(e): revise_edge_draft(cu(), intake, a.generator, e["edge_id"])  # P8
    def link(e): link_relation(gu(), e)  # P9
    def reconcile(e): reconcile_relations(gu(), e["absorbed_id"], e["root_id"])  # P10
    def built(e): mark_built(iu(), e["document_id"])
    def propose(e): propose_prompt(cu(), a.critic, e["batch_id"])  # P11
    def regression(e): run_regression(cu(), graph, intake, a.generator, a.critic, e["number"])  # P12
    def next_waiting(e): propose_next_waiting(cu(), a.critic)  # case 40
    def retire(e): retire_relations_of(gu(), e["node_id"])  # P13
    def cancel(e): cancel_batch(cu(), e["document_id"])  # P14
    def map_(e): map_input(SqlMappingUnitOfWork(engine), graph, a.embedder, a.extractor, e["request_id"])
    def communities(e):  # global search: re-summarise only the communities this build changed
        if settings.COMMUNITIES_AUTO and a.community_llm is not None:
            try:  # a failure must not retry the event: built and propose share it and already ran
                build_communities(engine, a.community_llm)
            except Exception:  # noqa: BLE001 - stale summaries only; POST /graph/communities/rebuild redoes it
                log.exception("community rebuild failed")

    return {
        "DocumentUploaded": [parse_],
        "NewVersionUploaded": [parse_],
        "DocumentParsed": [start],
        "ChangedPassagesDetected": [start],
        "PassagesRemoved": [remove],
        "BatchStarted": [building, generate],
        "NodeDraftGenerated": [verify],
        "NodeDraftRevised": [verify],
        "NodeDraftRejected": [revise],
        "NodeDraftAccepted": [commit, settle],
        "NodeDraftHumanApproved": [commit, settle],
        "NodeDraftDiscarded": [discarded, settle],
        "NodeCreated": [committed],
        "FactsAbsorbed": [committed],
        "NodeRevived": [committed],
        "NodesMerged": [reconcile],
        "EdgeDraftReady": [verify_edge],
        "EdgeDraftRevised": [verify_edge],
        "EdgeDraftRejected": [revise_edge],
        "EdgeDraftFlagged": [review_edge],
        "EdgeDraftNeedsReview": [settle],
        "EdgeDraftAccepted": [link, settle],
        "EdgeDraftDropped": [settle],
        "BatchSettled": [built, propose, communities],
        "PromptRevisionProposed": [regression],
        "PromptVersionActivated": [next_waiting],
        "PromptVersionRolledBack": [next_waiting],
        "NodeRetired": [retire],
        "DocumentDeleted": [cancel],
        "MappingRequested": [map_],
    }


def real_agents() -> Agents:
    from kg.construction.infrastructure.critic import Critic
    from kg.construction.infrastructure.generator_llm import LlmGenerator
    from kg.graph.infrastructure.same_node_judge_llm import LlmSameNodeJudge
    from kg.mapping.infrastructure.signal_extractor_llm import LlmSignalExtractor
    from kg.semantic.bertscore_local import LocalBertScorer
    from kg.semantic.embedder_st import SentenceTransformerEmbedder
    from kg.semantic.llm_openai_compat import OpenAICompatLlm

    engine = create_engine(settings.DATABASE_URL)
    from kg.semantic.llm_anthropic import AnthropicLlm
    from kg.semantic.ocr_anthropic import AnthropicOcr

    anthropic = settings.LLM_PROVIDER == "anthropic"
    llm = AnthropicLlm() if anthropic else OpenAICompatLlm()  # Agent 1
    check_llm = AnthropicLlm(model=settings.CHECK_CLAUDE_MODEL) if anthropic else llm  # Agent 2 checks, merge judge
    # Agent 2's relation checks; node checks keep check_llm (critic.py)
    edge_llm = AnthropicLlm(model=settings.CRITIC_CLAUDE_MODEL, effort=settings.CRITIC_EFFORT) if anthropic else llm
    extractor_llm = AnthropicLlm(model=settings.EXTRACTOR_CLAUDE_MODEL, effort=None) if anthropic else llm
    embedder = SentenceTransformerEmbedder()
    intake, graph, scorer, deep = IntakeQueries(engine), GraphQueries(engine), LocalBertScorer(), settings.DEEP_AGENTS
    if deep:
        from kg.construction.infrastructure import harness_critic, harness_generator
        from kg.graph.infrastructure import harness_judge
        from kg.mapping.infrastructure import harness_mapper
    agents = Agents(
        embedder,
        harness_generator.build(llm, graph, embedder) if "generator" in deep else LlmGenerator(llm),
        harness_critic.build(intake, embedder, scorer, check_llm, edge_llm) if "critic" in deep
        else Critic(intake, embedder, scorer, check_llm, edge_llm),
        harness_judge.build(check_llm) if "judge" in deep else LlmSameNodeJudge(check_llm),
        harness_mapper.build(extractor_llm, graph, embedder) if "mapper" in deep else LlmSignalExtractor(extractor_llm),
        AnthropicOcr() if anthropic else None,
        AnthropicLlm(model=settings.CHECK_CLAUDE_MODEL, effort=None) if anthropic else llm,
    )
    for name in ("generator", "critic", "judge", "mapper"):
        log.info("agent=%s mode=%s", name, "harness" if name in deep else "json")
    return agents


def _warm_up(graph: GraphQueries, embedder) -> None:
    lane = logging.getLogger("kg.mapping.fast_lane")
    try:
        started = time.monotonic()
        lane.info("warmed %d node fact vectors in %.1fs", warm_up(graph, embedder), time.monotonic() - started)
    except Exception as err:  # noqa: BLE001 - a cold cache is only slower, never wrong
        lane.warning(f"warm-up skipped: {err}")


def mapping_fast_lane(engine: Engine, agents: Agents) -> None:
    """Dedicated low-latency loop for MappingRequested so search queries never wait behind 15s draft LLM calls.
    Several of these run at once (KG_MAPPING_CONCURRENCY); `skip locked` gives each a different request."""
    graph = GraphQueries(engine)
    while True:
        try:
            with engine.begin() as conn:
                row = conn.execute(
                    text(
                        "select id, payload from outbox "
                        "where delivered_at is null and name = 'MappingRequested' and next_attempt_at <= now() "
                        "order by id limit 1 for update skip locked"
                    )
                ).first()
                if row:
                    map_input(SqlMappingUnitOfWork(engine), graph, agents.embedder, agents.extractor, row.payload["request_id"])
                    conn.execute(text("update outbox set delivered_at = now() where id = :id"), {"id": row.id})
                    continue
            time.sleep(0.2)
        except Exception as err:
            logging.getLogger("kg.mapping.fast_lane").warning(f"Error in fast lane mapping: {err}")
            time.sleep(0.5)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # keep the log about the agents: HTTP request lines (LLM, Hugging Face) only show at WARNING and above
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic", "openai", "huggingface_hub", "sentence_transformers",
                  "urllib3", "filelock"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # each lane holds its dispatch transaction while its handler opens up to two more (a read, then a write);
    # the default pool (5 + 10) ran out with 8 lanes and failed events with pool timeouts
    lanes = settings.WORKER_CONCURRENCY + settings.MAPPING_CONCURRENCY
    engine = create_engine(settings.DATABASE_URL, pool_size=3 * lanes, max_overflow=lanes, pool_pre_ping=True)
    agents = real_agents()
    table = handlers(engine, agents)
    threading.Thread(target=_warm_up, args=(GraphQueries(engine), agents.embedder), daemon=True).start()
    for _ in range(settings.MAPPING_CONCURRENCY):
        threading.Thread(target=mapping_fast_lane, args=(engine, agents), daemon=True).start()
    lanes = [threading.Thread(target=_dispatch_lane, args=(engine, table), daemon=True)
             for _ in range(settings.WORKER_CONCURRENCY)]
    for lane in lanes:
        lane.start()
    log.info("worker started: %d dispatch lanes, %d mapping lanes", len(lanes), settings.MAPPING_CONCURRENCY)
    for lane in lanes:
        lane.join()


def _dispatch_lane(engine: Engine, table: dict[str, list]) -> None:
    """One delivery loop; several run at once. `for update skip locked` gives each lane different events, and
    aggregates are saved with an optimistic version lock (D4), so a lost race is retried, never a lost write."""
    while True:
        try:
            if outbox.dispatch_once(engine, table, limit=1) == 0:
                time.sleep(1)  # shortcut: polling; a broker replaces it when outbox lag grows (plan §6)
        except Exception:  # noqa: BLE001 - e.g. the database restarting; keep the lane alive
            log.exception("dispatch lane error")
            time.sleep(2)


if __name__ == "__main__":
    main()
