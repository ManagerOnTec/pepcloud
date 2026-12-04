# Variáveis de ambiente — Cloud Run

O `.env` da raiz é para desenvolvimento local e continua ignorado pelo Git.
Ele está configurado com `DEBUG=true` e SQLite; não o copie para produção.
Use `gcp/cloudrun.env.yaml` para configurações não secretas do Cloud Run,
copiando o modelo `gcp/cloudrun.env.yaml.example`.

## Variáveis do app

- `DEBUG=False`: ativa o caminho de produção do `settings.py`.
- `ALLOWED_HOSTS`: nomes DNS separados por vírgula, sem `https://`. O projeto
  deriva `CSRF_TRUSTED_ORIGINS` desses nomes usando HTTPS.
- `USE_SQLITE=False`: seleciona PostgreSQL para produção. Quando `DEBUG=False`,
  SQLite também fica desativado por padrão caso `USE_SQLITE` seja omitido.
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` e `DB_SSLMODE`:
  use os dados de conexão do Neon. `DB_HOST` é apenas o hostname, sem
  `postgresql://`; a porta padrão é `5432` e o SSL padrão é `require`.
  `DB_PASSWORD` deve ser armazenada no Secret Manager.
- `GS_PROJECT_ID` e `GS_BUCKET_NAME`: projeto e bucket do Cloud Storage.
- Redis não é necessário: o projeto não usa cache Redis ativo.
- `CREATE_SUPERUSER=1`, `DJANGO_SUPERUSER_USERNAME=admin` e
  `DJANGO_SUPERUSER_EMAIL=admin@pepcloud.com.br`: criam a conta inicial no
  primeiro start, com senha padrão `admin`. Faça login como `admin` e troque
  a senha imediatamente. O entrypoint não redefine a senha se o usuário já
  existir. Mantenha o acesso ao serviço restrito até trocar essa senha.

`DJANGO_SUPERUSER_PASSWORD` não está no YAML: quando omitido, o entrypoint usa
`admin`. Se optar por outra senha inicial, guarde-a no Secret Manager.

`EMAIL_*` não é configurado pelo `settings.py` atual; definir essas variáveis
no Cloud Run não configura SMTP. Se o sistema precisar enviar e-mails, será
necessário adicionar a configuração SMTP ao Django.

## Segredos

Crie no Secret Manager e associe ao serviço Cloud Run:

- `SECRET_KEY`
- `FERNET_KEY`
- `DB_PASSWORD`

Não altere a `FERNET_KEY` após dados terem sido cifrados com ela: os dados
antigos deixam de poder ser decifrados.

Não configure `GCP_SERVICE_ACCOUNT_JSON_BASE64` no Cloud Run. Atribua uma
service account ao serviço e use Application Default Credentials. Dê a essa
identidade acesso aos segredos e acesso de leitura/escrita ao bucket,
conforme necessário. O banco Neon não usa a integração Cloud SQL.

## Preparar e publicar a configuração

1. Copie o modelo e preencha os identificadores reais:

   ```sh
   cp gcp/cloudrun.env.yaml.example gcp/cloudrun.env.yaml
   ```

2. Crie os segredos no Secret Manager e conceda à service account do Cloud Run
   acesso `Secret Manager Secret Accessor`.
3. Configure a saída de rede do Cloud Run para alcançar o endpoint Neon na
   porta `5432`. Se todo o tráfego sair por uma VPC, configure Cloud NAT.
4. Faça o deploy, substituindo os valores de projeto, região e service account:

   ```sh
   gcloud run deploy pepcloud \
     --project PROJECT_ID \
     --region REGION \
     --image managerontec/pepcloud:latest \
     --service-account SERVICE_ACCOUNT_EMAIL \
     --env-vars-file gcp/cloudrun.env.yaml \
     --set-secrets SECRET_KEY=pepcloud-secret-key:latest,FERNET_KEY=pepcloud-fernet-key:latest,DB_PASSWORD=pepcloud-db-password:latest \
     --port 8080
   ```

O YAML preenchido é ignorado pelo Git. Não use `--allow-unauthenticated` sem
decidir explicitamente que o serviço deve ser público.
