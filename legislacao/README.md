# Legislação usada pela IA

Coloque aqui os textos das normas que a IA deve consultar, **um arquivo por norma**, em `.md` ou `.txt` (UTF-8).

- **1ª linha:** o nome da norma, por exemplo `Lei nº 12.527, de 18 de novembro de 2011 (Lei de Acesso à Informação)`.
- **Artigos:** cada artigo começa numa linha própria com `Art. 1º`, `Art. 2º`… Assim a IA cita o artigo certo (`[L1] Lei nº 12.527… — Art. 7º`).
- Sem artigos (manuais, pareceres), o texto é dividido pelos títulos Markdown (`#`, `##`).
- Nomes de arquivo sugeridos: `lei_12527_2011_lai.md`, `decreto_7724_2012.md`, `lgpd_13709_2018.md`.
- Arquivos que começam com `README`, `LEIAME` ou `_` são ignorados.

Depois de enviar os arquivos para o GitHub (Add file → Upload files nesta pasta), o app Streamlit é reimplantado e a IA passa a usar a legislação nova.
Para o painel HTML offline, rode também `python codigo/gerar_unificado.py`.
