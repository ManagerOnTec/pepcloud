/*
 * Imagem da Evolução: o usuário pode ESCOLHER UM ARQUIVO ou CAPTURAR FOTO
 * (câmera), ambos os blocos visíveis no formulário.
 *
 * - Ao escolher arquivo, a captura pendente é limpa; ao capturar, o arquivo
 *   escolhido é limpo — sempre só UM anexo é enviado.
 * - A captura usa a câmera (getUserMedia) e grava a imagem em data URL no
 *   campo oculto `anexo_evolucao_data`, que o form converte em `anexo_evolucao`.
 */
(function () {
    function initEvolucaoAnexoEscolha() {
        const raiz = document.querySelector('.evolucao-anexo-escolha');
        if (!raiz || raiz.dataset.inicializado === '1') {
            return;
        }
        raiz.dataset.inicializado = '1';

        const campoFile = raiz.querySelector('.evolucao-anexo-file');
        const campoCaptura = raiz.querySelector('input[name="anexo_evolucao_data"]');
        const feedbackUpload = raiz.querySelector('[data-feedback="upload"]');
        const previewUpload = raiz.querySelector('[data-preview-target]') ?
            document.getElementById(raiz.querySelector('.evolucao-anexo-file').dataset.previewTarget) : null;

        const video = raiz.querySelector('video');
        const canvas = raiz.querySelector('canvas');
        const previewCam = raiz.querySelector('img[id^="evolucao-camera-preview-"]');
        const startBtn = raiz.querySelector('.evolucao-camera-start');
        const captureBtn = raiz.querySelector('.evolucao-camera-capture');
        const resetBtn = raiz.querySelector('.evolucao-camera-reset');
        const feedbackCam = raiz.querySelector('.evolucao-camera-feedback');

        let stream = null;
        let cameraReady = false;

        function setFeedbackCam(msg, erro) {
            if (!feedbackCam) return;
            feedbackCam.textContent = msg;
            feedbackCam.classList.toggle('text-danger', Boolean(erro));
        }

        function pararCamera() {
            if (stream) {
                stream.getTracks().forEach(function (t) { t.stop(); });
                stream = null;
            }
            if (video) {
                try { video.pause(); } catch (e) {}
                video.srcObject = null;
            }
            cameraReady = false;
            if (captureBtn) captureBtn.disabled = true;
        }



        // --- Upload: validação simples de extensão/tamanho + preview ---
        if (campoFile) {
            campoFile.addEventListener('change', function () {
                const file = campoFile.files && campoFile.files[0];
                if (!file) return;
                const ext = file.name.split('.').pop().toLowerCase();
                if (!['jpg', 'jpeg', 'png'].includes(ext)) {
                    if (feedbackUpload) feedbackUpload.textContent = 'Tipo de arquivo inválido. Envie JPG, JPEG ou PNG.';
                    campoFile.value = '';
                    return;
                }
                if (file.size > 5 * 1024 * 1024) {
                    if (feedbackUpload) feedbackUpload.textContent = 'O arquivo excede 5 MB.';
                    campoFile.value = '';
                    return;
                }
                if (feedbackUpload) feedbackUpload.textContent = '';
                if (campoCaptura) campoCaptura.value = '';
                pararCamera();
                if (previewCam) { previewCam.src = ''; previewCam.classList.add('d-none'); }
                if (previewUpload) {
                    previewUpload.innerHTML = '';
                    const img = document.createElement('img');
                    img.className = 'img-fluid img-thumbnail shadow-sm';
                    img.style.maxWidth = '220px';
                    img.style.maxHeight = '220px';
                    img.alt = 'Prévia da imagem';
                    img.src = URL.createObjectURL(file);
                    previewUpload.appendChild(img);
                }
            });
        }

        // --- Câmera ---
        async function ativarCamera() {
            setFeedbackCam('Preparando câmera...');
            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                setFeedbackCam('Este navegador não suporta captura de câmera.', true);
                return;
            }
            try {
                pararCamera();
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { width: { ideal: 1280 }, height: { ideal: 720 } },
                    audio: false,
                });
                video.srcObject = stream;
                video.setAttribute('autoplay', 'true');
                video.setAttribute('playsinline', 'true');
                video.muted = true;
                try { await video.play(); } catch (e) {}
                cameraReady = true;
                if (captureBtn) captureBtn.disabled = false;
                setFeedbackCam('Câmera ativa. Capture a imagem quando o enquadramento estiver correto.');
            } catch (err) {
                pararCamera();
                setFeedbackCam('Não foi possível acessar a câmera. Verifique a permissão do navegador e tente novamente.', true);
            }
        }

        function capturar() {
            if (!cameraReady || !video || !video.videoWidth) {
                setFeedbackCam('Ative a câmera antes de capturar.', true);
                return;
            }
            const ctx = canvas.getContext('2d');
            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            const dataUrl = canvas.toDataURL('image/png');
            if (campoCaptura) campoCaptura.value = dataUrl;
            if (previewCam) { previewCam.src = dataUrl; previewCam.classList.remove('d-none'); }
            // Captura substitui qualquer arquivo escolhido.
            if (campoFile) campoFile.value = '';
            pararCamera();
            setFeedbackCam('Imagem capturada com sucesso.');
        }

        function resetar() {
            if (campoCaptura) campoCaptura.value = '';
            if (previewCam) { previewCam.src = ''; previewCam.classList.add('d-none'); }
            pararCamera();
            setFeedbackCam('Nenhuma imagem capturada ainda.');
        }

        startBtn && startBtn.addEventListener('click', ativarCamera);
        captureBtn && captureBtn.addEventListener('click', capturar);
        resetBtn && resetBtn.addEventListener('click', resetar);

        window.addEventListener('beforeunload', pararCamera);

        // Re-render: se já existe captura no hidden, reexibe a prévia
        if (campoCaptura && campoCaptura.value) {
            if (previewCam) { previewCam.src = campoCaptura.value; previewCam.classList.remove('d-none'); }
        }
    }

    document.addEventListener('DOMContentLoaded', initEvolucaoAnexoEscolha);
})();