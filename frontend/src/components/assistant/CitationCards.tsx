import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FileText,
} from 'lucide-react';
import { AssistantCitations, RagCitation } from '../../types/assistant';

export interface CitationCardsProps {
  citations?: AssistantCitations | null;
  highlightedCitationId?: string | null;
}

function matchesCitationKey(rc: RagCitation, targetKey: string): boolean {
  const norm = targetKey.trim().toLowerCase();
  if (!norm) return false;
  const cid = (rc.citation_id || `DOC-${rc.document_id}`).toLowerCase();
  if (cid === norm) return true;

  const docCode = (rc.document_code || '').trim().toLowerCase();
  if (!docCode) return false;
  if (norm === docCode) return true;

  const article = (rc.article || rc.article_ref || '').trim().toLowerCase();
  const ruleCode = (rc.rule_code || '').trim().toLowerCase();
  if (article && norm === `${docCode}, ${article}`) return true;
  if (ruleCode && norm === `${docCode}, ${ruleCode}`) return true;
  return norm.startsWith(docCode) && Boolean(article && norm.includes(article));
}

/**
 * Displays verified SQL Citations and RAG Citations behind a single compact collapsible bar.
 * Collapsed by default across RAG, SQL, and HYBRID responses so the answer stays primary and uncluttered.
 * Clicking the bar or any inline citation expands full verifiable source metadata.
 */
export const CitationCards: React.FC<CitationCardsProps> = ({
  citations,
  highlightedCitationId,
}) => {
  const sqlCitations = citations?.sql ?? [];
  const ragCitations = citations?.rag ?? [];
  const [panelOpen, setPanelOpen] = useState(false);
  const [expandedDocs, setExpandedDocs] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!highlightedCitationId || ragCitations.length === 0) return;
    const matched = ragCitations.find((rc) => matchesCitationKey(rc, highlightedCitationId));
    if (matched) {
      const cid = matched.citation_id || `DOC-${matched.document_id}`;
      setPanelOpen(true);
      setExpandedDocs((prev) => ({ ...prev, [cid]: true }));
    }
  }, [highlightedCitationId, ragCitations]);

  if (sqlCitations.length === 0 && ragCitations.length === 0) {
    return null;
  }

  const hasDraftRag = ragCitations.some(
    (rc) => Boolean(rc.is_draft) || String(rc.document_status || '').trim().toUpperCase() === 'DỰ THẢO'
  );
  const hasProposedValues = ragCitations.some((rc) => Boolean(rc.has_proposed_values));

  const summaryCounts: string[] = [];
  if (sqlCitations.length > 0) summaryCounts.push(`${sqlCitations.length} dữ liệu SQL`);
  if (ragCitations.length > 0) summaryCounts.push(`${ragCitations.length} tài liệu`);
  const summaryLabel = `Nguồn tham khảo (${summaryCounts.join(' · ')})`;

  const toggleDoc = (key: string) => {
    setExpandedDocs((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div className="space-y-2.5 pt-2 border-t border-brand-border/80" data-testid="citation-cards">
      {/* Unified Collapsed-by-Default Toggle Bar */}
      <button
        type="button"
        onClick={() => setPanelOpen((prev) => !prev)}
        aria-expanded={panelOpen}
        data-testid="citations-toggle"
        className="w-full flex flex-wrap items-center justify-between gap-2 rounded-lg border border-brand-border/90 bg-slate-50/80 hover:bg-slate-100/80 px-3 py-2 text-left transition-colors"
      >
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          {ragCitations.length > 0 ? (
            <BookOpen className="w-3.5 h-3.5 text-brand-teal shrink-0" />
          ) : (
            <Database className="w-3.5 h-3.5 text-brand-blue shrink-0" />
          )}
          <span className="text-xs font-semibold text-slate-700">{summaryLabel}</span>
          {hasDraftRag && (
            <span
              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-50 border border-amber-300 text-[10px] font-bold text-amber-800"
              data-testid="rag-draft-badge-summary"
            >
              <AlertTriangle className="w-2.5 h-2.5" /> DỰ THẢO
            </span>
          )}
        </div>
        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-brand-teal shrink-0">
          <span>{panelOpen ? 'Thu gọn' : 'Xem chi tiết'}</span>
          {panelOpen ? (
            <ChevronDown className="w-3.5 h-3.5" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5" />
          )}
        </span>
      </button>

      {/* Expandable Full Verification Panel (SQL + RAG) */}
      {panelOpen && (
        <div className="space-y-3" data-testid="citations-panel">
          {/* SQL Citations Section — Operational Factual Data */}
          {sqlCitations.length > 0 && (
            <div className="space-y-1.5" data-testid="sql-citations-section">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600 uppercase tracking-wide">
                <Database className="w-3.5 h-3.5 text-brand-blue" />
                <span>Nguồn dữ liệu thực tế (SQL)</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {sqlCitations.map((sc, idx) => (
                  <div
                    key={`sql-cit-${idx}-${sc.source_label}`}
                    className="rounded-lg border border-blue-100 bg-blue-50/40 px-3 py-2 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <p className="font-semibold text-slate-800 leading-snug">{sc.source_label}</p>
                      {sc.verified && (
                        <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-brand-green bg-emerald-50 border border-emerald-200 rounded-full px-2 py-0.5 shrink-0">
                          <CheckCircle2 className="w-3 h-3" /> Đã đối chiếu
                        </span>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px] text-slate-600">
                      <span>Phạm vi: {sc.scope_label}</span>
                      {sc.period && <span>· Kỳ: {sc.period}</span>}
                      <span>· {sc.record_count} bản ghi</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* RAG Citations Section — Policy Documents & Clauses */}
          {ragCitations.length > 0 && (
            <div className="space-y-2" data-testid="rag-citations-section">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600 uppercase tracking-wide">
                <BookOpen className="w-3.5 h-3.5 text-brand-teal" />
                <span>Trích dẫn tài liệu &amp; điều khoản (RAG)</span>
              </div>

              {(hasDraftRag || hasProposedValues) && (
                <div
                  className="rounded-lg border border-amber-200 bg-amber-50/75 px-3 py-2 text-[11.5px] text-amber-900 flex items-start gap-2"
                  data-testid="rag-draft-warning-banner"
                >
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                  <p className="leading-relaxed">
                    {hasDraftRag && (
                      <>
                        <span className="font-semibold">Tài liệu DỰ THẢO:</span> Chỉ dùng tham khảo,
                        chưa phải quy định chính thức và không thay đổi logic chấm công/tính lương
                        hiện hành.
                      </>
                    )}
                    {hasDraftRag && hasProposedValues ? ' ' : ''}
                    {hasProposedValues && (
                      <>
                        Các giá trị có dấu{' '}
                        <code className="px-1 rounded bg-amber-100 font-semibold">[*]</code> là đề
                        xuất cần Công ty xác nhận.
                      </>
                    )}
                  </p>
                </div>
              )}

              <div className="space-y-1.5" data-testid="rag-citations-list">
                {ragCitations.map((rc) => {
                  const cid = rc.citation_id || `DOC-${rc.document_id}`;
                  const isHighlighted = Boolean(
                    highlightedCitationId && matchesCitationKey(rc, highlightedCitationId)
                  );
                  const isOpen = Boolean(expandedDocs[cid]);
                  const docTitle = rc.document_title || rc.title;
                  const isDraft =
                    Boolean(rc.is_draft) ||
                    String(rc.document_status || '').trim().toUpperCase() === 'DỰ THẢO';

                  const clauseParts: string[] = [];
                  if (rc.article) {
                    if (rc.section_title && rc.section_title !== docTitle) {
                      if (!rc.section_title.toLowerCase().includes(rc.article.toLowerCase())) {
                        clauseParts.push(rc.article);
                      }
                      clauseParts.push(rc.section_title);
                    } else {
                      clauseParts.push(rc.article);
                    }
                  } else {
                    const legacyClause = rc.article_ref || rc.section_title;
                    if (legacyClause && legacyClause !== docTitle) {
                      clauseParts.push(legacyClause);
                    }
                  }
                  const clauseLabel = clauseParts.join(' · ');

                  return (
                    <div
                      key={`${cid}-${rc.chunk_id ?? rc.document_id}`}
                      className={`rounded-lg border transition-colors ${
                        isHighlighted
                          ? 'border-brand-teal bg-teal-50/50 ring-1 ring-brand-teal/25'
                          : 'border-brand-border bg-white'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => toggleDoc(cid)}
                        className="w-full text-left px-3 py-2 flex items-start justify-between gap-2 hover:bg-slate-50 rounded-lg transition-colors"
                      >
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-teal-50 text-brand-teal border border-teal-200 text-[10px] font-bold">
                              {cid}
                            </span>
                            <span className="text-xs font-semibold text-slate-800 truncate">
                              {docTitle}
                            </span>
                            {rc.document_code && (
                              <span className="text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                                {rc.document_code}
                              </span>
                            )}
                            <span className="text-[10px] text-slate-500">{rc.version_label}</span>
                            {rc.document_status && (
                              <span
                                className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${
                                  isDraft
                                    ? 'bg-amber-100/90 text-amber-800'
                                    : 'bg-emerald-50 text-emerald-700'
                                }`}
                              >
                                {rc.document_status}
                              </span>
                            )}
                            {rc.rule_code && (
                              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700">
                                {rc.rule_code}
                              </span>
                            )}
                            {rc.has_proposed_values && (
                              <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-amber-50 border border-amber-200 text-amber-800">
                                Đề xuất [*]
                              </span>
                            )}
                            {rc.similarity !== null && rc.similarity !== undefined && (
                              <span className="text-[10px] text-slate-500">
                                · Độ khớp {Math.round(rc.similarity * 100)}%
                              </span>
                            )}
                            {rc.page_number !== null && rc.page_number !== undefined && (
                              <span className="text-[10px] text-slate-500">
                                · Trang {rc.page_number}
                              </span>
                            )}
                          </div>
                          {clauseLabel && (
                            <p className="text-[11px] text-slate-600 flex items-center gap-1">
                              <FileText className="w-3 h-3 text-slate-400 shrink-0" />
                              <span className="truncate">{clauseLabel}</span>
                            </p>
                          )}
                        </div>
                        <span className="text-slate-400 mt-0.5 shrink-0">
                          {isOpen ? (
                            <ChevronDown className="w-4 h-4" />
                          ) : (
                            <ChevronRight className="w-4 h-4" />
                          )}
                        </span>
                      </button>

                      {isOpen && rc.excerpt && (
                        <div className="px-3 pb-2.5 pt-1 border-t border-brand-border/60">
                          <p className="text-[11.5px] leading-relaxed text-slate-700 bg-slate-50/70 rounded-md border border-brand-border/70 p-2.5 whitespace-pre-line">
                            &ldquo;{rc.excerpt}&rdquo;
                          </p>
                          {(rc.effective_from || rc.original_file_name || rc.chapter) && (
                            <p className="mt-1.5 text-[10px] text-slate-500">
                              {rc.chapter ? `${rc.chapter}` : ''}
                              {rc.chapter && rc.original_file_name ? ' · ' : ''}
                              {rc.original_file_name ? `Tệp nguồn: ${rc.original_file_name}` : ''}
                              {(rc.chapter || rc.original_file_name) && rc.effective_from
                                ? ' · '
                                : ''}
                              {rc.effective_from ? `Hiệu lực từ: ${rc.effective_from}` : ''}
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
