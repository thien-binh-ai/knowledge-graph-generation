import React, { useEffect, useRef, useState } from 'react'
import {
  Check,
  CheckCircle2,
  Copy,
  FileCode,
  FileText,
  FileUp,
  Layers,
  PlusCircle,
  RefreshCw,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react'
import { deleteDocument, getDocuments, uploadDocument, uploadDocumentText, uploadNewVersion } from '../api'
import { DocumentRecord } from '../types'

const SAMPLE_TEXT = `Trường Đại học Quốc tế ban hành quy định xét cấp học bổng khuyến khích học tập cho sinh viên trình độ đại học.
Quỹ học bổng khuyến khích học tập được trích lập tối thiểu bằng 8% nguồn thu học phí hệ giáo dục chính quy của nhà trường.
Hội đồng xét cấp học bổng khuyến khích học tập có nhiệm vụ tư vấn giúp Hiệu trưởng xét cấp học bổng cho sinh viên.
Chủ tịch Hội đồng xét cấp học bổng là đại diện Ban Giám hiệu trường Đại học Quốc tế.
Phòng Đào tạo Đại học giữ vai trò thường trực và thư ký của Hội đồng xét cấp học bổng.
Phòng Kế hoạch Tài chính tham mưu bổ sung kinh phí học bổng và trực tiếp chi trả học bổng cho sinh viên.
Phòng Công tác Sinh viên cung cấp bảng xếp loại điểm rèn luyện và danh sách sinh viên bị kỷ luật.
Sinh viên muốn được xét cấp học bổng học tập phải đạt chuẩn tiếng Anh đầu vào và học chương trình đào tạo chính thức.
Điểm trung bình học tập của học kỳ dùng để xét cấp học bổng phải đạt từ loại Khá trở lên.
Điểm tất cả các môn trong học kỳ dùng để xét học bổng phải đạt từ 50 điểm trên thang điểm 100 trở lên.
Sinh viên phải tích lũy tối thiểu 15 tín chỉ trong học kỳ dùng để xét học bổng học tập.
Sinh viên có xin điểm hoãn thi hoặc điểm I trong học kỳ sẽ không được xét học bổng học tập.
Điểm rèn luyện của học kỳ dùng để xét cấp học bổng phải đạt xếp loại từ loại Khá trở lên.
Sinh viên không vi phạm quy chế và không bị kỷ luật từ mức khiển trách trở lên trong học kỳ xét học bổng.
Mỗi sinh viên theo học chương trình 4 năm được xét học bổng tối đa 7 học kỳ chính theo tiến độ chuẩn.
Mỗi sinh viên theo học chương trình 4,5 năm được xét học bổng tối đa 8 học kỳ chính theo tiến độ chuẩn.
Mức học bổng Loại III tương đương mức học bổng chuẩn 100% do Hiệu trưởng quyết định theo năm học.
Mức học bổng Loại II tương đương 110% mức học bổng chuẩn Loại III.
Mức học bổng Loại I tương đương 120% mức học bổng chuẩn Loại III.
Học bổng Loại I được phân bổ tối đa 10% tổng số suất học bổng.
Học bổng Loại II được phân bổ tối đa 30% tổng số suất học bổng.
Học bổng Loại III được phân bổ tối đa 60% tổng số suất học bổng.
Thứ tự ưu tiên phân bổ học bổng căn cứ trước hết vào Điểm trung bình học kỳ.
Tiêu chí ưu tiên thứ hai là Điểm rèn luyện học kỳ.
Tiêu chí ưu tiên thứ ba là Tổng số tín chỉ tích lũy trong học kỳ.
Tiêu chí ưu tiên thứ tư là Điểm trung bình tích lũy toàn khóa.
Học bổng tuyển sinh đầu vào gồm mức toàn phần hoặc bán phần do Hội đồng tuyển sinh phê duyệt.
Sinh viên được duy trì học bổng tuyển sinh nếu đạt điểm trung bình học kỳ từ loại Khá trở lên và điểm rèn luyện từ loại Khá trở lên.
Sinh viên duy trì học bổng tuyển sinh phải tích lũy tối thiểu 15 tín chỉ và đạt từ 50 trên 100 điểm cho tất cả các môn học.
Học bổng tuyển sinh được miễn giảm trực tiếp vào học phí theo từng học kỳ của sinh viên.`

interface DocumentManagerProps {
  documents: DocumentRecord[]
  setDocuments: React.Dispatch<React.SetStateAction<DocumentRecord[]>>
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

export const DocumentManager: React.FC<DocumentManagerProps> = ({
  documents,
  setDocuments,
  showToast,
}) => {
  // Upload State
  const [activeUploadMode, setActiveUploadMode] = useState<'pdf' | 'text'>('pdf')
  const [docFilename, setDocFilename] = useState('quy_dinh_hoc_bong_dhqt.pdf')
  const [docContent, setDocContent] = useState(SAMPLE_TEXT)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [uploading, setUploading] = useState(false)
  const [isDragging, setIsDragging] = useState(false)
  const [lastUploadedDoc, setLastUploadedDoc] = useState<DocumentRecord | null>(null)

  // Version Upload State
  const [versionDocId, setVersionDocId] = useState('')
  const [versionFile, setVersionFile] = useState<File | null>(null)
  const [versionUploading, setVersionUploading] = useState(false)

  // Deletion State
  const [deleteDocId, setDeleteDocId] = useState('')
  const [deleting, setDeleting] = useState(false)

  const [copiedId, setCopiedId] = useState<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const copyToClipboard = (text: string, id: string) => {
    navigator.clipboard.writeText(text)
    setCopiedId(id)
    setTimeout(() => setCopiedId(null), 1500)
    showToast('Document UUID copied', 'info')
  }

  // Load existing documents from backend on mount & periodically
  const fetchDocs = async () => {
    try {
      const docs = await getDocuments()
      setDocuments(docs)
    } catch (err) {
      // quiet fail if api not ready
    }
  }

  useEffect(() => {
    fetchDocs()
    const timer = setInterval(fetchDocs, 4000)
    return () => clearInterval(timer)
  }, [])

  // Drag and drop handlers
  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(true)
  }

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      const f = e.dataTransfer.files[0]
      setSelectedFile(f)
      setDocFilename(f.name)
      setActiveUploadMode('pdf')
    }
  }

  // Handle New Document Upload (PDF or Text) -> Injects into KG via Worker Pipeline
  const handleUploadDocument = async (e: React.FormEvent) => {
    e.preventDefault()
    setUploading(true)
    try {
      let res: { id: string; state: string }
      let name = docFilename
      if (activeUploadMode === 'pdf') {
        if (!selectedFile) {
          showToast('Vui lòng chọn file PDF để tải lên', 'error')
          setUploading(false)
          return
        }
        res = await uploadDocument(selectedFile)
        name = selectedFile.name
      } else {
        if (!docContent.trim()) {
          showToast('Vui lòng nhập nội dung tài liệu', 'error')
          setUploading(false)
          return
        }
        res = await uploadDocumentText(docFilename || 'document.txt', docContent)
      }

      const newRecord: DocumentRecord = {
        id: res.id,
        filename: name,
        state: res.state,
        version: 1,
        timestamp: new Date().toLocaleTimeString(),
      }

      setDocuments((prev) => [newRecord, ...prev.filter((d) => d.id !== res.id)])
      setLastUploadedDoc(newRecord)
      showToast(`Tải lên thành công! Đang tự động phân tích và inject vào Knowledge Graph...`, 'success')

      // Reset selection
      setSelectedFile(null)
      if (fileInputRef.current) fileInputRef.current.value = ''
    } catch (err: any) {
      showToast(err.message || 'Upload failed', 'error')
    } finally {
      setUploading(false)
    }
  }

  // Handle Upload New Version (C3)
  const handleUploadVersion = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!versionDocId.trim()) {
      showToast('Vui lòng nhập Document UUID cần cập nhật', 'error')
      return
    }

    setVersionUploading(true)
    try {
      let res: { id: string; state: string; queued: boolean }
      if (versionFile) {
        res = await uploadNewVersion(versionDocId.trim(), versionFile)
      } else {
        const file = new File([docContent], 'version_update.md', { type: 'text/markdown' })
        res = await uploadNewVersion(versionDocId.trim(), file)
      }

      setDocuments((prev) =>
        prev.map((d) =>
          d.id === versionDocId.trim()
            ? { ...d, state: res.state, queued: res.queued, version: (d.version || 1) + 1 }
            : d
        )
      )

      showToast(`Cập nhật phiên bản mới thành công (State: ${res.state})`, 'success')
      setVersionDocId('')
      setVersionFile(null)
    } catch (err: any) {
      showToast(err.message || 'Version upload failed', 'error')
    } finally {
      setVersionUploading(false)
    }
  }

  // Handle Delete Document (C4)
  const handleDelete = async (idToDelete: string) => {
    if (!idToDelete.trim()) {
      showToast('Vui lòng chỉ định Document UUID để xoá', 'error')
      return
    }
    if (!confirm(`Bạn có chắc muốn xoá tài liệu ${idToDelete}?`)) {
      return
    }

    setDeleting(true)
    try {
      await deleteDocument(idToDelete.trim())
      setDocuments((prev) =>
        prev.map((d) => (d.id === idToDelete.trim() ? { ...d, state: 'Deleted' } : d))
      )
      if (deleteDocId === idToDelete) setDeleteDocId('')
      showToast(`Đã xoá tài liệu ${idToDelete.slice(0, 8)}`, 'success')
    } catch (err: any) {
      showToast(err.message || 'Delete failed', 'error')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div>
      <div className="grid-2">
        {/* Left Column: PDF & Document Intake */}
        <div className="card">
          <div className="card-header flex-between">
            <div className="card-title">
              <FileUp size={18} color="#3b82f6" />
              <span>C1: Document Intake (Upload PDF & Auto Inject KG)</span>
            </div>
            <div className="flex-gap">
              <button
                className={`btn btn-sm ${activeUploadMode === 'pdf' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setActiveUploadMode('pdf')}
              >
                <FileText size={14} /> PDF File
              </button>
              <button
                className={`btn btn-sm ${activeUploadMode === 'text' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setActiveUploadMode('text')}
              >
                <FileCode size={14} /> Text / MD
              </button>
            </div>
          </div>

          <div className="card-body">
            <form onSubmit={handleUploadDocument}>
              {activeUploadMode === 'pdf' ? (
                <div>
                  {/* Drag and Drop Zone */}
                  <div
                    onDragOver={handleDragOver}
                    onDragLeave={handleDragLeave}
                    onDrop={handleDrop}
                    onClick={() => fileInputRef.current?.click()}
                    style={{
                      border: `2px dashed ${isDragging ? '#3b82f6' : 'var(--border)'}`,
                      borderRadius: 10,
                      padding: '2rem 1.5rem',
                      textAlign: 'center',
                      background: isDragging ? 'rgba(59, 130, 246, 0.08)' : 'rgba(15, 23, 42, 0.5)',
                      cursor: 'pointer',
                      transition: 'all 0.2s ease',
                      marginBottom: '1rem',
                    }}
                  >
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".pdf,.txt,.md"
                      style={{ display: 'none' }}
                      onChange={(e) => {
                        const f = e.target.files?.[0]
                        if (f) {
                          setSelectedFile(f)
                          setDocFilename(f.name)
                        }
                      }}
                    />

                    <div style={{ display: 'flex', justifyContent: 'center', marginBottom: '0.75rem' }}>
                      <div
                        style={{
                          width: 48,
                          height: 48,
                          borderRadius: '50%',
                          background: 'rgba(59, 130, 246, 0.15)',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                        }}
                      >
                        <Upload size={24} color="#60a5fa" />
                      </div>
                    </div>

                    <div style={{ fontSize: '0.95rem', fontWeight: 600, color: '#f1f5f9', marginBottom: '0.25rem' }}>
                      {selectedFile ? selectedFile.name : 'Kéo thả file PDF vào đây hoặc bấm để chọn file'}
                    </div>

                    <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                      {selectedFile
                        ? `Kích thước: ${(selectedFile.size / 1024).toFixed(1)} KB · Định dạng: ${selectedFile.type || 'PDF'}`
                        : 'Hỗ trợ các file .pdf, .txt, .md (Tự động trích xuất text & chia câu thông minh)'}
                    </div>
                  </div>

                  <div className="form-group">
                    <label className="form-label">Tên File hiển thị</label>
                    <input
                      type="text"
                      className="input"
                      value={docFilename}
                      onChange={(e) => setDocFilename(e.target.value)}
                      placeholder="e.g. quyet_dinh_884_dhqt.pdf"
                      required
                    />
                  </div>
                </div>
              ) : (
                <div>
                  <div className="form-group">
                    <label className="form-label">Filename</label>
                    <input
                      type="text"
                      className="input"
                      value={docFilename}
                      onChange={(e) => setDocFilename(e.target.value)}
                      placeholder="e.g. requirements.md"
                      required
                    />
                  </div>
                  <div className="form-group">
                    <div className="flex-between" style={{ marginBottom: '0.35rem' }}>
                      <label className="form-label" style={{ margin: 0 }}>Nội dung văn bản</label>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        style={{ padding: '0.15rem 0.5rem', fontSize: '0.75rem' }}
                        onClick={() => {
                          setDocContent(SAMPLE_TEXT)
                          setDocFilename('quy_dinh_hoc_bong_dhqt.md')
                        }}
                      >
                        Mẫu văn bản ĐHQT
                      </button>
                    </div>
                    <textarea
                      className="textarea"
                      rows={6}
                      value={docContent}
                      onChange={(e) => setDocContent(e.target.value)}
                      placeholder="Nhập hoặc dán các điều khoản, câu văn bản..."
                    />
                  </div>
                </div>
              )}

              {/* Ingestion Pipeline Notice */}
              <div
                style={{
                  background: 'rgba(59, 130, 246, 0.08)',
                  border: '1px solid rgba(59, 130, 246, 0.25)',
                  borderRadius: 8,
                  padding: '0.75rem 1rem',
                  marginBottom: '1rem',
                  fontSize: '0.78rem',
                  color: '#cbd5e1',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: '#60a5fa', fontWeight: 700, marginBottom: '0.3rem' }}>
                  <Sparkles size={14} /> TỰ ĐỘNG INJECT VÀO KNOWLEDGE GRAPH
                </div>
                <div>
                  Hệ thống xử lý: <strong>Upload</strong> ──▶ <strong>Extract Text & Embed Passages</strong> ──▶ <strong>Agent 1 Sinh Draft Node/Edge</strong> ──▶ <strong>Agent 2 Xác minh Precision/Recall</strong> ──▶ <strong>Inject vào Knowledge Graph</strong>.
                </div>
              </div>

              <button
                type="submit"
                disabled={uploading}
                className="btn btn-primary"
                style={{ width: '100%', padding: '0.65rem' }}
              >
                {uploading ? (
                  <>
                    <RefreshCw size={16} className="spinner" /> Đang tải lên và trích xuất PDF...
                  </>
                ) : (
                  <>
                    <Upload size={16} /> Upload & Inject vào Knowledge Graph
                  </>
                )}
              </button>
            </form>

            {/* Live Progress Card for Last Uploaded Doc */}
            {lastUploadedDoc && (
              <div
                style={{
                  marginTop: '1.25rem',
                  background: 'rgba(16, 185, 129, 0.08)',
                  border: '1px solid rgba(16, 185, 129, 0.3)',
                  borderRadius: 8,
                  padding: '0.75rem 1rem',
                }}
              >
                <div className="flex-between" style={{ marginBottom: '0.35rem' }}>
                  <span style={{ fontSize: '0.8rem', fontWeight: 700, color: '#34d399', display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                    <CheckCircle2 size={14} /> Tài liệu vừa nạp: {lastUploadedDoc.filename}
                  </span>
                  <span className="badge badge-yellow">{lastUploadedDoc.state}</span>
                </div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-dim)', fontFamily: 'var(--font-mono)' }}>
                  UUID: {lastUploadedDoc.id}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Update Version & Delete */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          {/* C3: Upload New Version */}
          <div className="card">
            <div className="card-header">
              <div className="card-title">
                <RefreshCw size={18} color="#f59e0b" />
                <span>C3: Upload Phiên bản mới (Diff Ingestion)</span>
              </div>
            </div>
            <div className="card-body">
              <form onSubmit={handleUploadVersion}>
                <div className="form-group">
                  <label className="form-label">Document UUID cần cập nhật</label>
                  <input
                    type="text"
                    className="input font-mono"
                    value={versionDocId}
                    onChange={(e) => setVersionDocId(e.target.value)}
                    placeholder="Nhập hoặc click từ danh sách bên dưới..."
                    required
                  />
                </div>

                <div className="form-group">
                  <label className="form-label">File mới (.pdf, .md, .txt)</label>
                  <input
                    type="file"
                    className="input"
                    accept=".pdf,.txt,.md"
                    onChange={(e) => setVersionFile(e.target.files?.[0] || null)}
                  />
                  {versionFile && (
                    <div style={{ marginTop: '0.35rem', fontSize: '0.75rem', color: '#fbbf24' }}>
                      Đã chọn: {versionFile.name} ({(versionFile.size / 1024).toFixed(1)} KB)
                    </div>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={versionUploading}
                  className="btn btn-secondary"
                  style={{ width: '100%', borderColor: 'rgba(245, 158, 11, 0.4)', color: '#fbbf24' }}
                >
                  {versionUploading ? (
                    <>
                      <RefreshCw size={16} className="spinner" /> Đang cập nhật phiên bản...
                    </>
                  ) : (
                    <>
                      <FileUp size={16} /> Gửi Phiên bản mới (PUT /documents)
                    </>
                  )}
                </button>
              </form>
            </div>
          </div>

          {/* C4: Delete Document */}
          <div className="card">
            <div className="card-header">
              <div className="card-title" style={{ color: 'var(--danger)' }}>
                <Trash2 size={18} />
                <span>C4: Delete Document</span>
              </div>
            </div>
            <div className="card-body">
              <div style={{ display: 'flex', gap: '0.75rem' }}>
                <input
                  type="text"
                  className="input font-mono"
                  placeholder="Target Document UUID..."
                  value={deleteDocId}
                  onChange={(e) => setDeleteDocId(e.target.value)}
                />
                <button
                  className="btn btn-danger"
                  disabled={deleting || !deleteDocId}
                  onClick={() => handleDelete(deleteDocId)}
                  style={{ whiteSpace: 'nowrap' }}
                >
                  {deleting ? 'Đang xoá...' : 'Xoá (204)'}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Uploaded Documents List */}
      <div className="card" style={{ marginTop: '1.5rem' }}>
        <div className="card-header flex-between">
          <div className="card-title">
            <Layers size={18} color="#3b82f6" />
            <span>Danh sách Tài liệu trong Hệ thống ({documents.length})</span>
          </div>
          <button className="btn btn-secondary btn-sm" onClick={fetchDocs}>
            <RefreshCw size={14} /> Làm mới
          </button>
        </div>

        <div className="card-body" style={{ padding: '0.75rem 1.5rem' }}>
          {documents.length === 0 ? (
            <div style={{ color: 'var(--text-dim)', textAlign: 'center', padding: '1.5rem' }}>
              Chưa có tài liệu nào trong cơ sở dữ liệu. Hãy tải lên file PDF ở trên để bắt đầu!
            </div>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '0.875rem' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border)', textAlign: 'left', color: 'var(--text-muted)' }}>
                    <th style={{ padding: '0.5rem 0.75rem' }}>Tên File</th>
                    <th style={{ padding: '0.5rem 0.75rem' }}>Document UUID</th>
                    <th style={{ padding: '0.5rem 0.75rem' }}>Trạng thái Ingestion</th>
                    <th style={{ padding: '0.5rem 0.75rem' }}>Số câu (Passages)</th>
                    <th style={{ padding: '0.5rem 0.75rem', textAlign: 'right' }}>Thao tác</th>
                  </tr>
                </thead>
                <tbody>
                  {documents.map((doc) => (
                    <tr key={doc.id} style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.05)' }}>
                      <td style={{ padding: '0.6rem 0.75rem', fontWeight: 600 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                          <FileText size={15} color="#60a5fa" />
                          <span>{doc.filename}</span>
                        </div>
                      </td>
                      <td style={{ padding: '0.6rem 0.75rem', fontFamily: 'var(--font-mono)', fontSize: '0.8rem' }}>
                        <span style={{ color: '#93c5fd' }}>{doc.id}</span>
                      </td>
                      <td style={{ padding: '0.6rem 0.75rem' }}>
                        <span
                          className={`badge ${
                            doc.state === 'Built'
                              ? 'badge-green'
                              : doc.state === 'Building'
                              ? 'badge-yellow'
                              : doc.state === 'Parsed'
                              ? 'badge-blue'
                              : doc.state === 'Deleted'
                              ? 'badge-red'
                              : 'badge-blue'
                          }`}
                        >
                          {doc.state}
                          {doc.queued ? ' (Queued)' : ''}
                        </span>
                      </td>
                      <td style={{ padding: '0.6rem 0.75rem', color: '#f1f5f9', fontSize: '0.82rem' }}>
                        {doc.passage_count !== undefined ? `${doc.passage_count} câu` : '-'}
                      </td>
                      <td style={{ padding: '0.6rem 0.75rem', textAlign: 'right' }}>
                        <div style={{ display: 'inline-flex', gap: '0.4rem' }}>
                          <button
                            className="btn btn-secondary btn-sm"
                            title="Copy UUID"
                            onClick={() => copyToClipboard(doc.id, doc.id)}
                          >
                            {copiedId === doc.id ? <Check size={12} color="#10b981" /> : <Copy size={12} />}
                          </button>
                          <button
                            className="btn btn-secondary btn-sm"
                            title="Chọn để cập nhật phiên bản"
                            onClick={() => {
                              setVersionDocId(doc.id)
                              showToast(`Đã chọn tài liệu ${doc.id.slice(0, 8)}`, 'info')
                            }}
                          >
                            <PlusCircle size={12} /> Phiên bản
                          </button>
                          {doc.state !== 'Deleted' && (
                            <button
                              className="btn btn-danger btn-sm"
                              title="Xoá tài liệu"
                              onClick={() => handleDelete(doc.id)}
                            >
                              <Trash2 size={12} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
