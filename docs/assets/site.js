// Os comandos permanecem selecionáveis quando a API de clipboard está indisponível.
if (navigator.clipboard?.writeText) {
    for (const block of document.querySelectorAll('pre[data-copy]')) {
        const controls = document.createElement('div');
        controls.className = 'code-tools';

        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = 'Copiar comandos';
        const heading = block.closest('section')?.querySelector('h2, h3');
        if (heading) {
            button.setAttribute('aria-label', `Copiar comandos — ${heading.textContent}`);
        }

        const status = document.createElement('span');
        status.setAttribute('role', 'status');
        button.addEventListener('click', async () => {
            status.textContent = '';
            try {
                await navigator.clipboard.writeText(block.textContent.trim());
                status.textContent = 'Comandos copiados.';
            } catch {
                status.textContent = 'Selecione os comandos para copiá-los manualmente.';
            }
        });

        controls.append(button, status);
        block.after(controls);
    }
}
