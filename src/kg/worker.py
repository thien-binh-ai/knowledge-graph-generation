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
from kg.construction.application.verify_edge_draft import endpoint_discarded, endpoints_committed, verify_edge_draft
from kg.construction.application.verify_node_draft import verify_node_draft
from kg.construction.infrastructure.sql_repositories import SqlConstructionUnitOfWork
from kg.graph.application.commit_node import commit_node, reconcile_relations
from kg.graph.application.link_relation import link_relation
from kg.graph.application.remove_provenance import remove_provenance, retire_relations_of
from kg.graph.infrastructure.sql_repositories import SqlGraphUnitOfWork
from kg.graph.public import GraphQueries
from kg.intake.application.parse_document import parse_document
from kg.intake.application.track_batch import mark_building, mark_built
from kg.intake.infrastructure.parser import parse
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.intake.public import IntakeQueries
from kg.mapping.application.map_input import map_input
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.shared import outbox, settings


@dataclass
class Agents:
    embedder: object
    generator: object  # Agent 1
    critic: object  # Agent 2
    judge: object  # merge confirmation (A4)
    extractor: object  # Agent 3 signals


def handlers(engine: Engine, a: Agents) -> dict[str, list]:
    intake, graph = IntakeQueries(engine), GraphQueries(engine)
    iu = lambda: SqlIntakeUnitOfWork(engine)  # noqa: E731
    cu = lambda: SqlConstructionUnitOfWork(engine)  # noqa: E731
    gu = lambda: SqlGraphUnitOfWork(engine, a.embedder.model_name)  # noqa: E731

    def parse_(e): parse_document(iu(), parse, a.embedder, e["document_id"])
    def start(e): start_batch(cu(), intake, e["document_id"], e["version"], e["passage_ids"])  # P1, P2
    def remove(e): remove_provenance(gu(), a.embedder, e["passage_ids"])  # P3
    def building(e): mark_building(iu(), e["document_id"], e["version"])
    def generate(e): generate_drafts(cu(), intake, graph, a.embedder, a.generator, e["batch_id"])
    def verify(e): verify_node_draft(cu(), a.critic, e["draft_id"], e["attempt"])  # P4
    def revise(e): revise_node_draft(cu(), intake, a.generator, e["draft_id"])  # P5
    def commit(e): commit_node(gu(), a.embedder, a.judge, e)  # P6
    def settle(e): settle_batch(cu(), e["batch_id"])  # P11
    def committed(e): e.get("draft_id") and endpoints_committed(cu(), e["draft_id"], e["node_id"])  # P7
    def discarded(e): endpoint_discarded(cu(), e["draft_id"])  # P7
    def verify_edge(e): verify_edge_draft(cu(), graph, a.critic, e["edge_id"], e["attempt"])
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
        "EdgeDraftAccepted": [link, settle],
        "EdgeDraftDropped": [settle],
        "BatchSettled": [built, propose],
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

    anthropic = settings.LLM_PROVIDER == "anthropic"
    llm = AnthropicLlm() if anthropic else OpenAICompatLlm()  # Agent 1
    check_llm = AnthropicLlm(model=settings.CHECK_CLAUDE_MODEL) if anthropic else llm  # Agent 2 checks, merge judge
    extractor_llm = AnthropicLlm(model=settings.EXTRACTOR_CLAUDE_MODEL, effort=None) if anthropic else llm
    embedder = SentenceTransformerEmbedder()
    return Agents(embedder, LlmGenerator(llm), Critic(IntakeQueries(engine), embedder, LocalBertScorer(), check_llm),
                  LlmSameNodeJudge(check_llm), LlmSignalExtractor(extractor_llm))


def mapping_fast_lane(engine: Engine, agents: Agents) -> None:
    """Dedicated low-latency loop for MappingRequested so search queries never wait behind 15s draft LLM calls."""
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
    engine = create_engine(settings.DATABASE_URL)
    agents = real_agents()
    table = handlers(engine, agents)
    threading.Thread(target=mapping_fast_lane, args=(engine, agents), daemon=True).start()
    while True:
        if outbox.dispatch_once(engine, table, limit=1) == 0:
            time.sleep(1)  # shortcut: polling; a broker replaces it when outbox lag grows (plan §6)


if __name__ == "__main__":
    main()
