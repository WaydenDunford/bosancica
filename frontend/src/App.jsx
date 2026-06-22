import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock3,
  Contrast,
  Download,
  Eye,
  EyeOff,
  FileImage,
  FileText,
  Folder,
  FolderOpen,
  Info,
  Languages,
  LoaderCircle,
  MoreHorizontal,
  ScrollText,
  Trash2,
  Upload,
  WandSparkles,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  deleteDocument,
  downloadFolder,
  fetchDocuments,
  saveTransliteration,
  transcribeDocument,
  updateWord,
  uploadDocument,
} from "./api";

const TRANSLITERATION_MODELS = [
  { value: "osnovni-demo", label: "Osnovni demo" },
  { value: "kontekstualni-demo", label: "Kontekstualni demo" },
  { value: "kraken-buduci", label: "Kraken budući" },
];

const MAX_UPLOAD_SIZE_BYTES = 50 * 1024 * 1024;
const SUPPORTED_EXTENSIONS = new Set(["jpg", "jpeg", "png", "tif", "tiff", "pdf"]);

export default function App() {
  const [documents, setDocuments] = useState([]);
  const [selectedDocumentId, setSelectedDocumentId] = useState(null);
  const [selectedWorkspaceView, setSelectedWorkspaceView] = useState("document");
  const [selectedModel, setSelectedModel] = useState(TRANSLITERATION_MODELS[0].value);
  const [loadingWorkspace, setLoadingWorkspace] = useState(true);
  const [isUploading, setIsUploading] = useState(false);
  const [isSavingEdited, setIsSavingEdited] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [invertViewer, setInvertViewer] = useState(false);
  const [contrastLevel, setContrastLevel] = useState(100);
  const [focusedWordId, setFocusedWordId] = useState(null);
  const [manualCorrectionText, setManualCorrectionText] = useState("");
  const [hoveredWordId, setHoveredWordId] = useState(null);
  const [toast, setToast] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isModelMenuOpen, setIsModelMenuOpen] = useState(false);
  const [openFolderMenuKey, setOpenFolderMenuKey] = useState(null);
  const [focusedWordAnchorRect, setFocusedWordAnchorRect] = useState(null);
  const [expandedFolders, setExpandedFolders] = useState({
    documents: true,
    results: true,
    edited: true,
  });

  const fileInputRef = useRef(null);
  const wordPopoverRef = useRef(null);
  const focusedWordTriggerRef = useRef(null);
  const modelMenuRef = useRef(null);
  const folderMenuRef = useRef(null);

  const activeDocument = useMemo(
    () => documents.find((document) => document.id === selectedDocumentId) || null,
    [documents, selectedDocumentId]
  );

  const selectedModelLabel = useMemo(
    () =>
      TRANSLITERATION_MODELS.find((model) => model.value === selectedModel)?.label ||
      TRANSLITERATION_MODELS[0].label,
    [selectedModel]
  );

  const workspaceTree = useMemo(
    () => ({
      documents,
      results: documents.map((document) => ({
        documentId: document.id,
        name:
          document.ocrResult?.name ||
          `${buildWorkspaceBaseName(document.name)}-ocr-rezultat.txt`,
      })),
      edited: documents
        .filter((document) => document.transliteration?.savedAt)
        .map((document) => ({
          documentId: document.id,
          name:
            document.transliteration?.name ||
            `${buildWorkspaceBaseName(document.name)}-uredjena-verzija.txt`,
        })),
    }),
    [documents]
  );

  useEffect(() => {
    void refreshWorkspace();
  }, []);

  useEffect(() => {
    const handleOutsideClick = (event) => {
      if (
        wordPopoverRef.current &&
        !wordPopoverRef.current.contains(event.target) &&
        !event.target.closest("[data-word-trigger='true']")
      ) {
        setFocusedWordId(null);
        setFocusedWordAnchorRect(null);
      }

      if (modelMenuRef.current && !modelMenuRef.current.contains(event.target)) {
        setIsModelMenuOpen(false);
      }

      if (
        folderMenuRef.current &&
        !folderMenuRef.current.contains(event.target) &&
        !event.target.closest("[data-folder-menu-trigger='true']")
      ) {
        setOpenFolderMenuKey(null);
      }
    };

    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  function showToast(message, type = "success") {
    setToast({ message, type });
    window.setTimeout(() => setToast(null), 3500);
  }

  function mergeDocument(nextDocument) {
    setDocuments((currentDocuments) => {
      const exists = currentDocuments.some((document) => document.id === nextDocument.id);

      if (!exists) {
        return [nextDocument, ...currentDocuments];
      }

      return currentDocuments.map((document) =>
        document.id === nextDocument.id ? nextDocument : document
      );
    });
  }

  function removeDocumentFromState(documentId) {
    setDocuments((currentDocuments) => {
      const remaining = currentDocuments.filter((document) => document.id !== documentId);

      setSelectedDocumentId((currentSelectedId) => {
        if (currentSelectedId !== documentId) {
          return currentSelectedId;
        }

        return remaining[0]?.id || null;
      });

      if (selectedDocumentId === documentId) {
        setSelectedWorkspaceView("document");
      }

      return remaining;
    });
  }

  function isSupportedFile(file) {
    const extension = file.name.split(".").pop()?.toLowerCase() || "";
    return file.type.startsWith("image/") || SUPPORTED_EXTENSIONS.has(extension);
  }

  function selectWorkspaceItem(documentId, view) {
    setSelectedDocumentId(documentId);
    setSelectedWorkspaceView(view);
    setFocusedWordId(null);
    setFocusedWordAnchorRect(null);
    setManualCorrectionText("");
  }

  function toggleFolder(folderKey) {
    setExpandedFolders((currentFolders) => ({
      ...currentFolders,
      [folderKey]: !currentFolders[folderKey],
    }));
  }

  function openUploadPicker() {
    setOpenFolderMenuKey(null);
    fileInputRef.current?.click();
  }

  async function refreshWorkspace() {
    setLoadingWorkspace(true);

    try {
      const documentsResponse = await fetchDocuments();
      setDocuments(documentsResponse);
      setSelectedDocumentId((currentSelectedId) => {
        if (
          currentSelectedId &&
          documentsResponse.some((document) => document.id === currentSelectedId)
        ) {
          return currentSelectedId;
        }

        return documentsResponse[0]?.id || null;
      });
    } catch (error) {
      console.error(error);
      showToast("Radni prostor nije mogao biti učitan.", "warning");
    } finally {
      setLoadingWorkspace(false);
    }
  }

  async function handleDeleteDocument(documentId) {
    try {
      await deleteDocument(documentId);
      removeDocumentFromState(documentId);
      showToast("Dokument je uklonjen.", "info");
    } catch (error) {
      console.error(error);
      showToast("Dokument nije mogao biti uklonjen.", "warning");
    }
  }

  async function runTranscription(documentId) {
    mergeDocument({
      ...(documents.find((document) => document.id === documentId) || {
        id: documentId,
        name: "Dokument",
        image: "",
        language: "Bosanski",
        created: new Date().toISOString(),
        words: [],
      }),
      status: "transcribing",
    });

    const updatedDocument = await transcribeDocument(documentId);
    mergeDocument(updatedDocument);
    setSelectedDocumentId(updatedDocument.id);
  }

  async function handleFiles(files) {
    if (!files || files.length === 0) {
      return;
    }

    const supportedFiles = [];
    let invalidTypeCount = 0;
    let tooLargeCount = 0;

    for (const file of Array.from(files)) {
      if (!isSupportedFile(file)) {
        invalidTypeCount += 1;
        continue;
      }

      if (file.size > MAX_UPLOAD_SIZE_BYTES) {
        tooLargeCount += 1;
        continue;
      }

      supportedFiles.push(file);
    }

    if (invalidTypeCount > 0) {
      showToast("Neke datoteke nisu podržane. Prihvatamo slike i PDF.", "warning");
    }

    if (tooLargeCount > 0) {
      showToast("Neke datoteke su veće od 50 MB i nisu učitane.", "warning");
    }

    if (supportedFiles.length === 0) {
      return;
    }

    setIsUploading(true);

    try {
      const uploadedDocuments = [];

      for (const file of supportedFiles) {
        const createdDocument = await uploadDocument(file, "Bosanski");
        uploadedDocuments.push(createdDocument);
        mergeDocument(createdDocument);
      }

      const firstUploadedDocument = uploadedDocuments[0] || null;

      if (firstUploadedDocument) {
        setSelectedDocumentId(firstUploadedDocument.id);
        setSelectedWorkspaceView("document");
      }

      showToast(`Uspješno učitano: ${uploadedDocuments.length} datoteka.`, "success");

      for (const document of uploadedDocuments) {
        await runTranscription(document.id);
      }
    } catch (error) {
      console.error(error);
      showToast("Učitavanje nije uspjelo. Pokušajte ponovo.", "warning");
    } finally {
      setIsUploading(false);
      setIsDragging(false);

      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    }
  }

  async function handleWordReplacement(word, replacement) {
    if (!activeDocument || !replacement.trim()) {
      return;
    }

    try {
      const updatedDocument = await updateWord(activeDocument.id, word.id, replacement.trim());
      mergeDocument(updatedDocument);
      setManualCorrectionText("");
      setFocusedWordId(null);
      setFocusedWordAnchorRect(null);
      showToast("Izmjena je unesena.", "success");
    } catch (error) {
      console.error(error);
      showToast("Izmjena nije mogla biti unesena.", "warning");
    }
  }

  async function handleTranscribeCurrentDocument() {
    if (!activeDocument) {
      return;
    }

    try {
      await runTranscription(activeDocument.id);
      showToast("Obrada je pokrenuta.", "success");
    } catch (error) {
      console.error(error);
      showToast("Obrada nije mogla biti pokrenuta.", "warning");
    }
  }

  async function handleSaveEditedDocument() {
    if (!activeDocument || activeDocument.words.length === 0) {
      showToast("Nema sadržaja za spremanje.", "warning");
      return;
    }

    setIsSavingEdited(true);

    try {
      const updatedDocument = await saveTransliteration(activeDocument.id, selectedModel);
      mergeDocument(updatedDocument);
      setSelectedWorkspaceView("latin");
      showToast("Uređena verzija je sačuvana.", "success");
    } catch (error) {
      console.error(error);
      showToast(error.message || "Uređena verzija nije mogla biti sačuvana.", "warning");
    } finally {
      setIsSavingEdited(false);
    }
  }

  async function handleFolderDownload(folderKey) {
    try {
      await downloadFolder(folderKey);
      setOpenFolderMenuKey(null);
      showToast("Preuzimanje je pokrenuto.", "info");
    } catch (error) {
      console.error(error);
      showToast(error.message || "Folder nije mogao biti preuzet.", "warning");
    }
  }

  function handleExportText(view = selectedWorkspaceView) {
    if (!activeDocument) {
      showToast("Nema sadržaja za preuzimanje.", "warning");
      return;
    }

    const exportMode = view === "ocr" ? "ocr" : "latin";
    const content =
      exportMode === "ocr"
        ? activeDocument.ocrResult?.text || ""
        : activeDocument.words.map((word) => word.text).join(" ");

    if (!content.trim()) {
      showToast("Nema sadržaja za preuzimanje.", "warning");
      return;
    }

    const blob = new Blob(
      [
        `Dokument: ${activeDocument.name}\n`,
        `Model: ${selectedModelLabel}\n`,
        `Kreirano: ${formatDate(activeDocument.created)}\n`,
        `Prikaz: ${exportMode === "ocr" ? "Rezultat OCR-a" : "Uređena verzija"}\n\n`,
        content,
      ],
      { type: "text/plain;charset=utf-8" }
    );

    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${buildWorkspaceBaseName(activeDocument.name)}-${
      exportMode === "ocr" ? "ocr-rezultat" : "uredjena-verzija"
    }.txt`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const viewerFilter = `${invertViewer ? "invert(1) hue-rotate(180deg)" : ""} contrast(${contrastLevel}%)`;
  const showingOcrView = selectedWorkspaceView === "ocr";

  return (
    <div className="parchment-bg min-h-screen overflow-x-hidden text-[#2f261d] lg:h-screen lg:overflow-hidden">
      <AnimatePresence>
        {toast && (
          <motion.div
            initial={{ opacity: 0, y: 20, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 12, scale: 0.98 }}
            className="fixed bottom-5 right-5 z-50 flex items-center gap-3 rounded-2xl border border-black/10 bg-[#fbf4e5] px-4 py-3 shadow-2xl"
          >
            {toast.type === "success" && <CheckCircle2 className="h-5 w-5 text-emerald-700" />}
            {toast.type === "info" && <Info className="h-5 w-5 text-sky-700" />}
            {toast.type === "warning" && <AlertTriangle className="h-5 w-5 text-amber-700" />}
            <span className="text-sm font-medium">{toast.message}</span>
          </motion.div>
        )}
      </AnimatePresence>

      <main className="h-full px-3 py-3 lg:min-h-0 lg:overflow-hidden lg:px-4 lg:py-4">
        <div className="grid gap-4 lg:h-full lg:min-h-0 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[340px_minmax(0,1fr)]">
          <div className="flex min-h-0 flex-col gap-4">
            <div ref={modelMenuRef} className="relative">
              <button
                type="button"
                onClick={() => setIsModelMenuOpen((current) => !current)}
                className="inline-flex h-12 w-full items-center justify-between gap-4 rounded-[22px] border border-[#cfba90] bg-[#f8efdd] px-4 text-left shadow-[0_10px_24px_rgba(97,70,39,0.12)] transition hover:border-[#a97a49] hover:bg-[#f5ead6] cursor-pointer"
              >
                <span className="inline-flex min-w-0 items-center gap-2">
                  <WandSparkles className="h-4 w-4 shrink-0 text-[#7c5631]" />
                  <span className="min-w-0">
                    <span className="block text-[10px] font-semibold uppercase tracking-[0.24em] text-[#8a6d48]">
                      Odaberi model
                    </span>
                    <span className="block truncate text-sm font-semibold text-[#47311c]">
                      {selectedModelLabel}
                    </span>
                  </span>
                </span>
                <ChevronDown
                  className={`h-4 w-4 shrink-0 text-[#7c5631] transition ${
                    isModelMenuOpen ? "rotate-180" : ""
                  }`}
                />
              </button>

              <AnimatePresence>
                {isModelMenuOpen && (
                  <motion.div
                    initial={{ opacity: 0, y: 8, scale: 0.98 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0, y: 8, scale: 0.98 }}
                    className="absolute left-0 top-full z-40 mt-2 w-full rounded-[24px] border border-[#d9c7a2] bg-[#fff9ef] p-2 shadow-[0_18px_45px_rgba(95,69,40,0.18)]"
                  >
                    {TRANSLITERATION_MODELS.map((model) => {
                      const selected = model.value === selectedModel;

                      return (
                        <button
                          key={model.value}
                          type="button"
                          onClick={() => {
                            setSelectedModel(model.value);
                            setIsModelMenuOpen(false);
                            showToast("Promjena modela je za sada samo vizuelna.", "info");
                          }}
                          className={`flex w-full items-center justify-between gap-3 rounded-2xl px-3 py-3 text-left text-sm transition cursor-pointer ${
                            selected
                              ? "bg-[#f4e5c6] text-[#3f2b18]"
                              : "text-[#5f4931] hover:bg-[#f7eedb]"
                          }`}
                        >
                          <span>{model.label}</span>
                          {selected ? <Check className="h-4 w-4 text-[#7c5631]" /> : null}
                        </button>
                      );
                    })}
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            <section className="rounded-[30px] border border-[#deccaa] bg-[#fbf6ea] shadow-[0_12px_40px_rgba(94,69,40,0.12)] lg:min-h-0 lg:flex-1 lg:overflow-hidden">
              <div className="flex h-full min-h-0 flex-col">
                <div className="border-b border-[#eadaba] px-5 py-4">
                  <p className="text-xs font-semibold uppercase tracking-[0.28em] text-[#8a6d48]">
                    Radni prostor
                  </p>
                </div>

                <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
                  <WorkspaceFolder
                    title="Učitani dokumenti"
                    count={workspaceTree.documents.length}
                    expanded={expandedFolders.documents}
                    menuOpen={openFolderMenuKey === "documents"}
                    allowUpload
                    folderMenuRef={folderMenuRef}
                    onToggle={() => toggleFolder("documents")}
                    onToggleMenu={() =>
                      setOpenFolderMenuKey((current) =>
                        current === "documents" ? null : "documents"
                      )
                    }
                    onDownload={() => void handleFolderDownload("documents")}
                    onUpload={openUploadPicker}
                  >
                    {workspaceTree.documents.length === 0 ? (
                      <TreeEmptyState />
                    ) : (
                      workspaceTree.documents.map((document) => {
                        const selected =
                          selectedDocumentId === document.id &&
                          selectedWorkspaceView === "document";

                        return (
                          <div key={document.id} className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => selectWorkspaceItem(document.id, "document")}
                              className={`flex min-w-0 flex-1 items-center gap-3 rounded-2xl px-3 py-2.5 text-left transition cursor-pointer ${
                                selected
                                  ? "bg-[#f4e5c6] text-[#3f2b18]"
                                  : "text-[#5f4931] hover:bg-[#f7eedb]"
                              }`}
                            >
                              {isImageLikeDocument(document.name) ? (
                                <FileImage className="h-4 w-4 shrink-0" />
                              ) : (
                                <FileText className="h-4 w-4 shrink-0" />
                              )}
                              <span className="min-w-0 flex-1">
                                <span className="block truncate text-sm font-semibold">
                                  {document.name}
                                </span>
                                <span className="block text-xs text-[#7d6850]">
                                  {formatDate(document.created)}
                                </span>
                              </span>
                            </button>

                            <button
                              type="button"
                              onClick={() => void handleDeleteDocument(document.id)}
                              className="inline-flex h-9 w-9 items-center justify-center rounded-full text-[#8a6d48] transition hover:bg-[#f1e5cc] hover:text-[#b13d2b] cursor-pointer"
                              title="Ukloni dokument"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        );
                      })
                    )}
                  </WorkspaceFolder>

                  <WorkspaceFolder
                    title="Rezultati"
                    count={workspaceTree.results.length}
                    expanded={expandedFolders.results}
                    menuOpen={openFolderMenuKey === "results"}
                    folderMenuRef={folderMenuRef}
                    onToggle={() => toggleFolder("results")}
                    onToggleMenu={() =>
                      setOpenFolderMenuKey((current) => (current === "results" ? null : "results"))
                    }
                    onDownload={() => void handleFolderDownload("results")}
                  >
                    {workspaceTree.results.length === 0 ? (
                      <TreeEmptyState />
                    ) : (
                      workspaceTree.results.map((resultItem) => (
                        <WorkspaceLeaf
                          key={`ocr-${resultItem.documentId}`}
                          icon={<ScrollText className="h-4 w-4 shrink-0" />}
                          label={resultItem.name}
                          selected={
                            selectedDocumentId === resultItem.documentId &&
                            selectedWorkspaceView === "ocr"
                          }
                          onClick={() => selectWorkspaceItem(resultItem.documentId, "ocr")}
                        />
                      ))
                    )}
                  </WorkspaceFolder>

                  <WorkspaceFolder
                    title="Uređena verzija"
                    count={workspaceTree.edited.length}
                    expanded={expandedFolders.edited}
                    menuOpen={openFolderMenuKey === "edited"}
                    folderMenuRef={folderMenuRef}
                    onToggle={() => toggleFolder("edited")}
                    onToggleMenu={() =>
                      setOpenFolderMenuKey((current) => (current === "edited" ? null : "edited"))
                    }
                    onDownload={() => void handleFolderDownload("edited")}
                  >
                    {workspaceTree.edited.length === 0 ? (
                      <TreeEmptyState />
                    ) : (
                      workspaceTree.edited.map((editedItem) => (
                        <WorkspaceLeaf
                          key={`edited-${editedItem.documentId}`}
                          icon={<Languages className="h-4 w-4 shrink-0" />}
                          label={editedItem.name}
                          selected={
                            selectedDocumentId === editedItem.documentId &&
                            selectedWorkspaceView === "latin"
                          }
                          onClick={() => selectWorkspaceItem(editedItem.documentId, "latin")}
                        />
                      ))
                    )}
                  </WorkspaceFolder>
                </div>
              </div>
            </section>

            <section className="rounded-[30px] border border-[#deccaa] bg-[#fbf6ea] p-5 shadow-[0_12px_40px_rgba(94,69,40,0.12)]">
              <div
                role="button"
                tabIndex={0}
                onClick={() => fileInputRef.current?.click()}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
                onDragOver={(event) => {
                  event.preventDefault();
                  setIsDragging(true);
                }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setIsDragging(false);
                  void handleFiles(event.dataTransfer.files);
                }}
                className={`rounded-[28px] border-2 border-dashed px-5 py-8 text-center transition cursor-pointer ${
                  isDragging
                    ? "border-[#8c6239] bg-[#f7edd9]"
                    : "border-[#dac8a4] bg-[#f9f2e3] hover:border-[#b68b59] hover:bg-[#f7eedc]"
                }`}
              >
                <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-full bg-[#efe2c4] text-[#7f5c35]">
                  {isUploading ? (
                    <LoaderCircle className="h-8 w-8 animate-spin" />
                  ) : (
                    <Upload className="h-8 w-8" />
                  )}
                </div>

                <div className="mt-4 space-y-2">
                  <p className="font-display text-base font-bold tracking-[0.1em] text-[#4f3921]">
                    {isUploading ? "Učitavanje je u toku" : "Odaberi datoteke"}
                  </p>
                  <p className="text-xs font-semibold uppercase tracking-[0.22em] text-[#8a6d48]">
                    JPG · PNG · TIFF · PDF · do 50 MB
                  </p>
                </div>

                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*,.pdf,application/pdf"
                  multiple
                  className="hidden"
                  onChange={(event) => void handleFiles(event.target.files)}
                />
              </div>
            </section>
          </div>

          <section className="lg:min-h-0 lg:overflow-hidden">
            {loadingWorkspace ? (
              <div className="flex h-full min-h-[24rem] items-center justify-center rounded-[30px] border border-[#dfcfac] bg-[#fbf6ea] shadow-[0_16px_50px_rgba(94,69,40,0.12)]">
                <div className="text-center">
                  <LoaderCircle className="mx-auto h-8 w-8 animate-spin text-[#8c6239]" />
                  <p className="mt-3 font-display text-sm font-bold tracking-[0.12em] text-[#4f3921]">
                    Učitavanje radnog prostora
                  </p>
                </div>
              </div>
            ) : activeDocument ? (
              <div className="grid gap-4 lg:h-full lg:min-h-0 xl:grid-cols-[minmax(0,1.02fr)_minmax(0,0.98fr)]">
                <section className="rounded-[30px] border border-[#dfcfac] bg-[#fbf6ea] shadow-[0_16px_50px_rgba(94,69,40,0.12)] lg:min-h-0 lg:overflow-hidden">
                  <div className="flex h-full flex-col">
                    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#eadaba] px-5 py-4">
                      <div>
                        <p className="text-xs font-semibold uppercase tracking-[0.28em] text-[#8a6d48]">
                          Pregled rukopisa
                        </p>
                        <h3 className="font-display text-lg font-bold tracking-[0.1em] text-[#3f2b18]">
                          {activeDocument.name}
                        </h3>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <ViewerButton
                          onClick={() => setZoom((current) => Math.max(0.6, current - 0.1))}
                          icon={<ZoomOut className="h-4 w-4" />}
                          label="Umanji prikaz"
                        />
                        <ViewerButton
                          onClick={() => setZoom((current) => Math.min(2.2, current + 0.1))}
                          icon={<ZoomIn className="h-4 w-4" />}
                          label="Uvećaj prikaz"
                        />
                        <ViewerButton
                          onClick={() => setInvertViewer((current) => !current)}
                          icon={
                            invertViewer ? (
                              <EyeOff className="h-4 w-4" />
                            ) : (
                              <Eye className="h-4 w-4" />
                            )
                          }
                          label={invertViewer ? "Normalan prikaz" : "Invertuj prikaz"}
                        />
                      </div>
                    </div>

                    <div className="flex items-center gap-4 border-b border-[#f0e3c7] px-5 py-3 text-sm text-[#6f5b46]">
                      <label className="inline-flex items-center gap-2">
                        <Contrast className="h-4 w-4 text-[#8a6d48]" />
                        Kontrast
                      </label>
                      <input
                        type="range"
                        min={60}
                        max={180}
                        value={contrastLevel}
                        onChange={(event) => setContrastLevel(Number(event.target.value))}
                        className="w-full accent-[#8c6239] cursor-pointer"
                      />
                      <span className="font-mono-soft text-xs">{contrastLevel}%</span>
                    </div>

                    <div className="relative flex min-h-[24rem] flex-1 items-start justify-center overflow-auto bg-[#f3ead8] p-6">
                      <div
                        className="rounded-[28px] border border-[#cfbc99] bg-[#fdf8ee] p-5 shadow-[0_18px_50px_rgba(88,63,36,0.18)] transition"
                        style={{ transform: `scale(${zoom})`, transformOrigin: "top center" }}
                      >
                        <img
                          src={activeDocument.image}
                          alt={activeDocument.name}
                          className="max-h-[900px] w-auto rounded-[20px] object-contain"
                          style={{ filter: viewerFilter.trim() }}
                        />
                      </div>
                    </div>
                  </div>
                </section>

                <section className="rounded-[30px] border border-[#dfcfac] bg-[#fbf6ea] shadow-[0_16px_50px_rgba(94,69,40,0.12)] lg:min-h-0 lg:overflow-hidden">
                  {showingOcrView ? (
                    <OcrPanel
                      document={activeDocument}
                      onExport={() => handleExportText("ocr")}
                    />
                  ) : (
                    <LatinPanel
                      document={activeDocument}
                      focusedWordId={focusedWordId}
                      hoveredWordId={hoveredWordId}
                      manualCorrectionText={manualCorrectionText}
                      isSavingEdited={isSavingEdited}
                      focusedWordAnchorRect={focusedWordAnchorRect}
                      wordPopoverRef={wordPopoverRef}
                      focusedWordTriggerRef={focusedWordTriggerRef}
                      onSetFocusedWordId={setFocusedWordId}
                      onSetFocusedWordAnchorRect={setFocusedWordAnchorRect}
                      onSetManualCorrectionText={setManualCorrectionText}
                      onSetHoveredWordId={setHoveredWordId}
                      onWordReplacement={handleWordReplacement}
                      onExport={() => handleExportText("latin")}
                      onSaveEditedDocument={() => void handleSaveEditedDocument()}
                      onTranscribeCurrentDocument={handleTranscribeCurrentDocument}
                    />
                  )}
                </section>
              </div>
            ) : (
              <div className="flex h-full min-h-[24rem] items-center justify-center rounded-[30px] border border-[#dfcfac] bg-[#fbf6ea] shadow-[0_16px_50px_rgba(94,69,40,0.12)]">
                <EmptyState
                  icon={<FileText className="h-10 w-10 text-[#8c6239]/50" />}
                  title="Nema aktivnog dokumenta"
                />
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}

function WorkspaceFolder({
  title,
  count,
  expanded,
  menuOpen,
  allowUpload = false,
  folderMenuRef,
  onToggle,
  onToggleMenu,
  onDownload,
  onUpload,
  children,
}) {
  return (
    <section className="rounded-[26px] border border-[#e2d3b4] bg-[#fff9ef] p-3">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onToggle}
          className="flex min-w-0 flex-1 items-center justify-between gap-3 rounded-2xl px-3 py-2 text-left transition hover:bg-[#f7eedb] cursor-pointer"
        >
          <span className="inline-flex min-w-0 items-center gap-2">
            {expanded ? (
              <FolderOpen className="h-4 w-4 shrink-0 text-[#7c5631]" />
            ) : (
              <Folder className="h-4 w-4 shrink-0 text-[#7c5631]" />
            )}
            <span className="truncate text-sm font-semibold text-[#47311c]">{title}</span>
          </span>
          <span className="inline-flex items-center gap-2 text-xs uppercase tracking-[0.18em] text-[#8a6d48]">
            {count}
            {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
          </span>
        </button>

        <div className="relative">
          <button
            type="button"
            data-folder-menu-trigger="true"
            onClick={onToggleMenu}
            className="inline-flex h-9 w-9 items-center justify-center rounded-full text-[#8a6d48] transition hover:bg-[#f1e5cc] hover:text-[#6b4b2b] cursor-pointer"
            title="Opcije foldera"
          >
            <MoreHorizontal className="h-4 w-4" />
          </button>

          <AnimatePresence>
            {menuOpen && (
              <motion.div
                ref={folderMenuRef}
                initial={{ opacity: 0, y: 8, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 8, scale: 0.98 }}
                className="absolute right-0 top-full z-30 mt-2 w-48 rounded-[20px] border border-[#d9c7a2] bg-[#fff9ef] p-2 shadow-[0_18px_45px_rgba(95,69,40,0.18)]"
              >
                <button
                  type="button"
                  onClick={onDownload}
                  className="flex w-full items-center gap-2 rounded-2xl px-3 py-2.5 text-left text-sm text-[#5f4931] transition hover:bg-[#f7eedb] cursor-pointer"
                >
                  <Download className="h-4 w-4" />
                  Preuzmi folder
                </button>

                <button
                  type="button"
                  onClick={allowUpload ? onUpload : undefined}
                  disabled={!allowUpload}
                  className="flex w-full items-center gap-2 rounded-2xl px-3 py-2.5 text-left text-sm text-[#5f4931] transition hover:bg-[#f7eedb] cursor-pointer disabled:cursor-not-allowed disabled:opacity-45"
                >
                  <Upload className="h-4 w-4" />
                  Učitaj u folder
                </button>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      {expanded ? <div className="mt-2 max-h-52 space-y-1 overflow-y-auto pr-1">{children}</div> : null}
    </section>
  );
}

function WorkspaceLeaf({ icon, label, selected, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-center gap-3 rounded-2xl px-3 py-2.5 text-left transition cursor-pointer ${
        selected ? "bg-[#f4e5c6] text-[#3f2b18]" : "text-[#5f4931] hover:bg-[#f7eedb]"
      }`}
    >
      {icon}
      <span className="min-w-0 flex-1 truncate text-sm font-semibold">{label}</span>
    </button>
  );
}

function TreeEmptyState() {
  return (
    <div className="flex h-10 items-center justify-center rounded-2xl border border-dashed border-[#d8c49e] bg-[#f9f2e3] text-[#b39a71]">
      <Folder className="h-4 w-4" />
    </div>
  );
}

function OcrPanel({ document, onExport }) {
  const resultStatus = document.ocrResult?.status || document.status;
  const resultText = document.ocrResult?.text || "";

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#eadaba] px-5 py-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.28em] text-[#8a6d48]">
            Rezultat OCR-a
          </p>
          <h3 className="font-display text-lg font-bold tracking-[0.1em] text-[#3f2b18]">
            {document.ocrResult?.name || "Rezultat obrade"}
          </h3>
        </div>

        <ActionButton onClick={onExport} tone="primary" disabled={!resultText.trim()}>
          <Download className="h-4 w-4" />
          Preuzmi TXT
        </ActionButton>
      </div>

      <div className="flex-1 overflow-auto px-5 py-6">
        {resultStatus === "pending" && !resultText ? (
          <EmptyState
            icon={<Clock3 className="h-10 w-10 text-[#8c6239]/50" />}
            title="Rezultat čeka obradu"
          />
        ) : resultStatus === "transcribing" ? (
          <EmptyState
            icon={<LoaderCircle className="h-10 w-10 animate-spin text-[#8c6239]" />}
            title="Obrada je u toku"
          />
        ) : resultStatus === "error" ? (
          <EmptyState
            icon={<AlertTriangle className="h-10 w-10 text-[#b13d2b]" />}
            title="Greška u obradi"
          />
        ) : (
          <div className="parchment-sheet rounded-[28px] border border-[#d9c7a3] px-6 py-8 shadow-[inset_0_0_60px_rgba(210,190,150,0.25)]">
            <div className="mb-6 text-[11px] uppercase tracking-[0.28em] text-[#8d7b61]">
              <span className="font-mono-soft">Tekst OCR-a</span>
            </div>
            <p className="font-historic whitespace-pre-wrap text-[1.2rem] leading-9 text-[#342413] md:text-[1.4rem]">
              {resultText || " "}
            </p>

            {document.warning ? (
              <div className="mt-6 rounded-[22px] border border-[#e6d4b5] bg-[#f9f0dd] px-4 py-3 text-sm text-[#6d5842]">
                <span className="inline-flex items-center gap-2">
                  <Info className="h-4 w-4 text-[#8c6239]" />
                  {document.warning}
                </span>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}

function LatinPanel({
  document,
  focusedWordId,
  hoveredWordId,
  manualCorrectionText,
  isSavingEdited,
  focusedWordAnchorRect,
  wordPopoverRef,
  focusedWordTriggerRef,
  onSetFocusedWordId,
  onSetFocusedWordAnchorRect,
  onSetManualCorrectionText,
  onSetHoveredWordId,
  onWordReplacement,
  onExport,
  onSaveEditedDocument,
  onTranscribeCurrentDocument,
}) {
  const focusedWord = document.words.find((word) => word.id === focusedWordId) || null;

  useEffect(() => {
    if (!focusedWordId) {
      focusedWordTriggerRef.current = null;
      onSetFocusedWordAnchorRect(null);
      return;
    }

    const updateAnchorPosition = () => {
      if (!focusedWordTriggerRef.current) {
        return;
      }

      onSetFocusedWordAnchorRect(focusedWordTriggerRef.current.getBoundingClientRect());
    };

    updateAnchorPosition();
    window.addEventListener("resize", updateAnchorPosition);
    globalThis.document.addEventListener("scroll", updateAnchorPosition, true);

    return () => {
      window.removeEventListener("resize", updateAnchorPosition);
      globalThis.document.removeEventListener("scroll", updateAnchorPosition, true);
    };
  }, [focusedWordId, focusedWordTriggerRef, onSetFocusedWordAnchorRect]);

  return (
    <div className="flex h-full flex-col">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#eadaba] px-5 py-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.28em] text-[#8a6d48]">
            Uređena verzija
          </p>
          <h3 className="font-display text-lg font-bold tracking-[0.1em] text-[#3f2b18]">
            {document.transliteration?.name || "Uređena verzija"}
          </h3>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <ActionButton
            onClick={onSaveEditedDocument}
            disabled={document.words.length === 0 || isSavingEdited}
            tone="secondary"
          >
            {isSavingEdited ? (
              <LoaderCircle className="h-4 w-4 animate-spin" />
            ) : (
              <Check className="h-4 w-4" />
            )}
            Sačuvaj
          </ActionButton>
          <ActionButton onClick={onExport} disabled={document.words.length === 0} tone="primary">
            <Download className="h-4 w-4" />
            Preuzmi TXT
          </ActionButton>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-5 py-6">
        {document.status === "pending" && (
          <EmptyState
            icon={<Clock3 className="h-10 w-10 text-[#8c6239]/50" />}
            title="Dokument čeka obradu"
            action={
              <ActionButton onClick={() => void onTranscribeCurrentDocument()} tone="primary">
                <LoaderCircle className="h-4 w-4" />
                Pokreni obradu
              </ActionButton>
            }
          />
        )}

        {document.status === "transcribing" && (
          <EmptyState
            icon={<LoaderCircle className="h-10 w-10 animate-spin text-[#8c6239]" />}
            title="Obrada je u toku"
          />
        )}

        {document.status === "error" && (
          <EmptyState
            icon={<AlertTriangle className="h-10 w-10 text-[#b13d2b]" />}
            title="Greška u obradi"
          />
        )}

        {document.status === "completed" && (
          <div className="parchment-sheet min-h-[30rem] rounded-[28px] border border-[#d9c7a3] px-6 py-8 shadow-[inset_0_0_60px_rgba(210,190,150,0.25)]">
            <div className="mb-6 text-[11px] uppercase tracking-[0.28em] text-[#8d7b61]">
              <span className="font-mono-soft">Uređena verzija</span>
            </div>

            <div className="flex flex-wrap items-start gap-x-2 gap-y-4 text-[1.35rem] leading-9 text-[#342413] md:text-[1.55rem]">
              {document.words.map((word) => {
                const style = getConfidenceStyle(word);
                const isFocused = focusedWordId === word.id;

                return (
                  <span key={word.id} className="relative inline-flex">
                    <button
                      type="button"
                      data-word-trigger="true"
                      onClick={(event) => {
                        if (isFocused) {
                          onSetFocusedWordId(null);
                          onSetFocusedWordAnchorRect(null);
                          return;
                        }

                        focusedWordTriggerRef.current = event.currentTarget;
                        onSetFocusedWordId(word.id);
                        onSetFocusedWordAnchorRect(event.currentTarget.getBoundingClientRect());
                        onSetManualCorrectionText(word.text);
                      }}
                      onMouseEnter={() => onSetHoveredWordId(word.id)}
                      onMouseLeave={() => onSetHoveredWordId(null)}
                      className={`cursor-pointer rounded-md px-1 py-0.5 transition ${style.className} ${
                        hoveredWordId === word.id ? "shadow-sm" : ""
                      } ${isFocused ? "ring-2 ring-[#8c6239]/25" : ""}`}
                      title={`Pouzdanost ${word.confidence}%`}
                    >
                      {word.text}
                    </button>
                  </span>
                );
              })}
            </div>

            <WordSuggestionPopover
              word={focusedWord}
              anchorRect={focusedWordAnchorRect}
              manualCorrectionText={manualCorrectionText}
              wordPopoverRef={wordPopoverRef}
              onClose={() => {
                onSetFocusedWordId(null);
                onSetFocusedWordAnchorRect(null);
              }}
              onManualCorrectionChange={onSetManualCorrectionText}
              onWordReplacement={onWordReplacement}
            />

            {document.warning ? (
              <div className="mt-6 rounded-[22px] border border-[#e6d4b5] bg-[#f9f0dd] px-4 py-3 text-sm text-[#6d5842]">
                <span className="inline-flex items-center gap-2">
                  <Info className="h-4 w-4 text-[#8c6239]" />
                  {document.warning}
                </span>
              </div>
            ) : null}
          </div>
        )}
      </div>

      <footer className="border-t border-[#eadaba] px-5 py-4">
        <div className="flex flex-wrap items-center gap-4 text-xs text-[#705c47]">
          <LegendChip color="bg-red-400" label="<50 kritično" />
          <LegendChip color="bg-orange-400" label="50-69 nisko povjerenje" />
          <LegendChip color="bg-yellow-400" label="70-84 pregled" />
          <LegendChip color="bg-stone-300" label="85+ sigurno" />
          <LegendChip color="bg-emerald-400" label="prihvaćeno" />
        </div>
      </footer>
    </div>
  );
}

function WordSuggestionPopover({
  word,
  anchorRect,
  manualCorrectionText,
  wordPopoverRef,
  onClose,
  onManualCorrectionChange,
  onWordReplacement,
}) {
  const portalTarget =
    typeof window !== "undefined" && globalThis.document?.body
      ? globalThis.document.body
      : null;

  if (!word || !anchorRect || !portalTarget) {
    return null;
  }

  const style = getConfidenceStyle(word);
  const overlayWidth = 288;
  const viewportWidth = window.innerWidth;
  const horizontalPadding = 16;
  const left = Math.min(
    Math.max(anchorRect.left + anchorRect.width / 2 - overlayWidth / 2, horizontalPadding),
    viewportWidth - overlayWidth - horizontalPadding
  );
  const showAbove = anchorRect.top > 320;
  const top = showAbove ? anchorRect.top - 12 : anchorRect.bottom + 12;

  return createPortal(
    <AnimatePresence>
      <motion.div
        ref={wordPopoverRef}
        initial={{ opacity: 0, y: 8, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 8, scale: 0.98 }}
        className="fixed z-[200] w-72 rounded-[22px] border border-[#d8c49e] bg-[#fffaf0] p-4 text-sm text-[#463321] shadow-[0_28px_60px_rgba(57,39,19,0.28)]"
        style={{
          top: `${top}px`,
          left: `${left}px`,
          transform: showAbove ? "translateY(-100%)" : "none",
        }}
      >
        <div className="mb-3 flex items-center justify-between gap-3 border-b border-[#efe2c6] pb-3">
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-[0.25em] text-[#8a6d48]">
              Pouzdanost
            </p>
            <p className="font-display text-sm font-bold tracking-[0.08em]">
              {word.confidence}% / {style.label}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-9 w-9 items-center justify-center rounded-full bg-[#f4ead5] text-[#6f593e] cursor-pointer"
          >
            <Check className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-2">
          <p className="text-[10px] font-semibold uppercase tracking-[0.25em] text-[#8a6d48]">
            Prijedlozi
          </p>
          {word.alternatives.length === 0 ? (
            <p className="rounded-2xl bg-[#f6ecda] px-3 py-2 text-xs text-[#78634d]">
              Bez dodatnih prijedloga.
            </p>
          ) : (
            word.alternatives.map((alternative) => (
              <button
                key={`${word.id}-${alternative}`}
                type="button"
                onClick={() => void onWordReplacement(word, alternative)}
                className="block w-full rounded-2xl border border-[#ead8b4] bg-[#faf3e2] px-3 py-2 text-left text-sm font-semibold text-[#523b22] transition hover:border-[#b68958] hover:bg-[#f2e1bc] cursor-pointer"
              >
                {alternative}
              </button>
            ))
          )}
        </div>

        <div className="mt-4 border-t border-[#efe2c6] pt-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.25em] text-[#8a6d48]">
            Ispravka
          </p>
          <div className="mt-2 flex gap-2">
            <input
              value={manualCorrectionText}
              onChange={(event) => onManualCorrectionChange(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  void onWordReplacement(word, manualCorrectionText);
                }
              }}
              className="min-w-0 flex-1 rounded-2xl border border-[#d8c49e] bg-white px-3 py-2 text-sm outline-none focus:border-[#8c6239]"
            />
            <button
              type="button"
              onClick={() => void onWordReplacement(word, manualCorrectionText)}
              className="inline-flex h-10 items-center justify-center rounded-2xl bg-[#7f5c35] px-3 py-2 text-xs font-semibold uppercase tracking-[0.22em] text-[#fff8eb] cursor-pointer"
            >
              Primijeni
            </button>
          </div>
        </div>
      </motion.div>
    </AnimatePresence>,
    portalTarget
  );
}

function ActionButton({ children, disabled = false, onClick, tone = "secondary" }) {
  const toneClass =
    tone === "primary"
      ? "bg-[#7f5c35] text-[#fff8eb] hover:bg-[#684928]"
      : "border border-[#cfbb91] bg-[#f5ead2] text-[#5b452c] hover:border-[#8c6239] hover:text-[#3d2914]";

  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`inline-flex h-11 items-center justify-center gap-2 rounded-full px-4 text-xs font-semibold uppercase tracking-[0.22em] transition cursor-pointer disabled:cursor-not-allowed disabled:opacity-60 ${toneClass}`}
    >
      {children}
    </button>
  );
}

function ViewerButton({ onClick, icon, label }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex h-10 w-10 items-center justify-center rounded-full border border-[#d6c39f] bg-[#f5ead2] text-[#5d482d] transition hover:border-[#8c6239] hover:text-[#3c2915] cursor-pointer"
      title={label}
    >
      {icon}
    </button>
  );
}

function LegendChip({ color, label }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`h-2.5 w-4 rounded-full ${color}`} />
      {label}
    </span>
  );
}

function EmptyState({ icon, title, description, action }) {
  return (
    <div className="mx-auto flex max-w-md flex-col items-center justify-center px-6 py-16 text-center">
      {icon}
      <h3 className="mt-4 font-display text-lg font-bold tracking-[0.1em] text-[#402d19]">
        {title}
      </h3>
      {description ? <p className="mt-2 text-sm text-[#6f5b46]">{description}</p> : null}
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}

function getConfidenceStyle(word) {
  if (word.accepted) {
    return {
      label: "prihvaćeno",
      className: "bg-emerald-100 text-emerald-900",
    };
  }

  if (word.confidence >= 85) {
    return {
      label: "sigurno",
      className: "bg-transparent text-[#342413]",
    };
  }

  if (word.confidence >= 70) {
    return {
      label: "pregled",
      className: "bg-yellow-200/80 text-yellow-950",
    };
  }

  if (word.confidence >= 50) {
    return {
      label: "slabo",
      className: "bg-orange-200/80 text-orange-950",
    };
  }

  return {
    label: "kritično",
    className: "bg-red-200/80 text-red-950",
  };
}

function formatDate(value) {
  return new Intl.DateTimeFormat("bs-BA", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function buildWorkspaceBaseName(documentName) {
  return documentName.replace(/\.[^.]+$/, "");
}

function isImageLikeDocument(documentName) {
  return /\.(jpg|jpeg|png|tif|tiff)$/i.test(documentName);
}
