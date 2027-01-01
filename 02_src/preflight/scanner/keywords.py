"""Every word list and mapping the scanner uses, in one place.

When a scan misses something, or flags something it shouldn't, the fix usually
belongs in this file rather than in the scanner code.
"""

# ---------------------------------------------------------------------------
# collect.py: what never gets scanned
# ---------------------------------------------------------------------------

# "Anything over 200KB", read as 200 KiB. A file of exactly this size is kept.
MAX_FILE_BYTES = 200 * 1024

# Folder names skipped at any depth inside the scanned repo. Folders above the
# repo don't count, so a repo that lives under ~/build/ is still scanned.
SKIP_DIRS = frozenset({
    # From the brief
    "node_modules", ".git", "venv", "__pycache__", "dist",
    # Other environments, caches and version-control folders
    ".venv", "site-packages", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".hg", ".svn",
    # Third-party code copied into the repo: its models and config aren't the founder's.
    # .terraform/ holds downloaded providers and modules; the .tf files beside it are read.
    "vendor", "bower_components", "Pods", ".terraform",
    # Build output and reports that repeat the real source (build/ is handled by CONFIG_ONLY_DIRS)
    ".next", ".nuxt", ".svelte-kit", "coverage",
})

# Folders that usually hold generated output (JavaScript bundles, Python build copies) but that
# some layouts use for deployment config, such as Go's build/package/Dockerfile. Inside them only
# files matching INFRA_FILE_PATTERNS are read.
CONFIG_ONLY_DIRS = frozenset({"build"})

# Where storage hints and dependency lists live. Never add a file that matches these to a skip
# list; tests enforce it. Matched case-insensitively against the file name.
INFRA_FILE_PATTERNS = (
    "*.tf", "*.tfvars",
    "Dockerfile", "Dockerfile.*", "*.Dockerfile",
    "*.yaml", "*.yml",  # docker-compose, Kubernetes manifests, app.yaml, serverless.yml, CI config
    "pyproject.toml", "Pipfile", "setup.py", "setup.cfg", "requirements*.txt", "package.json",
    "vercel.json", "netlify.toml",
)

# File names skipped wherever they appear.
SKIP_FILE_NAMES = frozenset({
    # Lockfiles: generated, often huge, and full of packages the app never calls directly.
    # Safe to skip only because the manifests beside them (package.json, pyproject.toml, ...) are read.
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Pipfile.lock", "uv.lock", "composer.lock", "Gemfile.lock", "Cargo.lock", "go.sum",
    ".terraform.lock.hcl",
    # Operating-system clutter
    ".DS_Store", "Thumbs.db",
})

# Generated files: a minified bundle is one enormous line, and a source map embeds copies of the source.
SKIP_FILE_SUFFIXES = (".min.js", ".min.css", ".map")

# File types skipped without being opened (compared lower-case). Anything else that
# turns out to be binary (PDFs, spreadsheets, archives, databases) is skipped with a
# warning instead, because those can hold personal data the scanner can't read.
SKIP_EXTENSIONS = frozenset({
    # Images, including SVG
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svg", ".tif", ".tiff", ".heic", ".avif", ".psd",
    # Fonts
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    # Audio and video
    ".mp3", ".wav", ".ogg", ".flac", ".m4a", ".mp4", ".mov", ".avi", ".mkv", ".webm",
    # Compiled code, native libraries and app packages
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib", ".exe", ".o", ".a", ".lib", ".class",
    ".jar", ".war", ".whl", ".wasm", ".apk", ".aab", ".ipa",
})

# Bundled copies of published front-end libraries aren't read as the founder's code.
# Unread, a library too big to read would hold a whole repo back from an all-clear, and a comment in its own source
# could read as consent evidence. A file is part of a library when all four hold:
#   1. its extension is one of BUNDLED_EXTENSIONS;
#   2. a folder on its path is one of STATIC_ASSET_FOLDERS;
#   3. its first BUNDLED_BANNER_BYTES hold every pattern of one library's banner below;
#   4. that library's name is in the file's name, or in the name of a folder between the static-asset folder and it.
# A file under the size limit also counts when its extension is one of
# BUNDLED_EXTENSIONS or BUNDLED_SOURCE_EXTENSIONS and it sits inside a folder named for the library that directly holds
# a file carrying that library's banner: Bootstrap's _images.scss has no banner of its own, and bootstrap.scss beside
# it does. Either way the file is still listed in scan_status.skipped, with collect.BUNDLED_SKIP as its reason, and
# Agent 5 lists the library under things to confirm. A theme compiled from a library keeps the library's banner but
# not its name, so it stays unread code: an e-commerce app's soft-design-system.css is Bootstrap's banner over a
# theme's own colours.
# Each banner was checked against the published files: jQuery 1.12.4, 2.2.4 and 3.7.1; Bootstrap 3.3.7, 3.4.1, 4.6.2
# and 5.3.3; Font Awesome 4.7.0, 5.15.4 and 6.5.1; CKEditor 4, a 2015 build and 4.22.1. A name is matched with case
# and punctuation ignored, so a folder called font-awesome-4.7.0 names Font Awesome. Not matched, by design: jQuery
# plugins and jQuery UI, Bootstrap's add-ons and Bootstrap Icons, whose banners are their own.
BUNDLED_EXTENSIONS = (".js", ".css")
BUNDLED_SOURCE_EXTENSIONS = (".scss", ".sass", ".less")
STATIC_ASSET_FOLDERS = frozenset({"static", "assets", "public"})
BUNDLED_BANNER_BYTES = 2048
BUNDLED_LIBRARIES = {
    # library: (every pattern its banner holds, the name its file or folder carries)
    "CKEditor": ((r"CKSource", r"ckeditor\.com"), "ckeditor"),
    "Bootstrap": ((r"Bootstrap\s+v\d", r"getbootstrap\.com"), "bootstrap"),
    "jQuery": ((r"jQuery (?:JavaScript Library )?v\d", r"jquery\.org/license"), "jquery"),
    "Font Awesome": ((r"Font Awesome", r"fontawesome\.(?:com|io)"), "fontawesome"),
}


# ---------------------------------------------------------------------------
# paths.py: test code, which storage.py and sdks.py skip, and markup, which storage.py skips
# ---------------------------------------------------------------------------

# A file is test code when any folder on its repo-relative path has one of these names (compared lower-case)...
TEST_DIRS = frozenset({"tests", "test", "__tests__", "__mocks__", "spec", "testdata", "e2e", "cypress"})
# ...or when its name matches one of these, compared lower-case.
TEST_FILE_PATTERNS = (
    "test_*.py", "*_test.py", "conftest.py", "*.test.[jt]s", "*.test.[jt]sx", "*.spec.[jt]s", "*.spec.[jt]sx",
    "*_test.go", "*_spec.rb",
)

# Page markup and stylesheets, which storage.py doesn't read: where data is kept is
# configured in code and configuration, and a page's <img src="https://s3.amazonaws.com/..."> shows a picture from
# someone's bucket, not a place the app keeps anything. An e-commerce app's UI-kit demo page gave four such lines.
# paths.is_markup compares a file's last extension with these, lower-case, so base.html.j2 is markup.
MARKUP_EXTENSIONS = (".html", ".htm", ".xhtml", ".jinja", ".jinja2", ".j2", ".njk", ".hbs", ".handlebars",
                     ".mustache", ".ejs", ".pug", ".jade", ".liquid", ".twig", ".erb")
STYLESHEET_EXTENSIONS = (".css", ".scss", ".sass", ".less", ".styl")


# ---------------------------------------------------------------------------
# storage.py: where data is kept, and which cloud regions are in Saudi Arabia
# ---------------------------------------------------------------------------
#
# RECHECK both tables when AWS or Azure opens its Saudi region, and at least
# once a quarter. Last verified 2026-09-14 against each provider's own region
# documentation or announcement.
#
# A region code only means something alongside its provider. Alibaba Cloud's
# me-central-1 is Riyadh, but AWS's me-central-1 is the UAE; Alibaba's me-east-1
# is Dubai. Never treat a code as Saudi without knowing whose code it is.

# Generally available now: data stored in these regions stays in the Kingdom.
LIVE_SAUDI_REGIONS = {
    "gcp": {"me-central2": "Dammam"},
    "oracle": {"me-jeddah-1": "Jeddah", "me-riyadh-1": "Riyadh"},
    "alibaba": {"me-central-1": "Riyadh"},  # partner region, operated by SCCC
    "tencent": {"me-saudi-arabia": "Riyadh"},
    # Huawei's documentation names the region "ME-Riyadh", but none of the pages checked
    # gives its API region ID. Add the ID only once a Huawei page confirms it.
    "huawei": {},
}

# Announced but NOT live. An announced region is not an in-country region: treating
# one as the other tells a founder their data stays in Saudi Arabia when it can't.
# Nothing here counts as in-Kingdom until it moves into LIVE_SAUDI_REGIONS.
ANNOUNCED_SAUDI_REGIONS = {
    "aws": {
        "expected": "December 2026",
        # Circulates online but appears in no AWS-published region table.
        "unverified_codes": ("me-central-2",),
    },
    "azure": {
        # Microsoft, 31 August 2026: "Saudi Arabia East", available to customers in November 2026.
        "expected": "November 2026",
        # Not published by Microsoft. Azure turns display names into region names this way (UAE North is
        # uaenorth), so a repo that writes it is using the announced region, which isn't live.
        "unverified_codes": ("saudiarabiaeast",),
    },
}

# Region codes by shape, with the providers that use each shape. A code matches as a whole token in any letter
# case, and a zone suffix (eu-west-1a, me-central2-b) is dropped. When a shape has several providers, the code
# resolves only if exactly one of them is named on its line, in its Terraform block or in its file.
REGION_SHAPES = (
    # AWS's shape, reused by Alibaba Cloud and Huawei Cloud: AWS me-central-1 is the UAE, Alibaba's is Riyadh.
    (r"(?:af|ap|ca|cn|eu|il|la|me|mx|sa|tr|us)(?:-gov|-iso|-isob)?-"
     r"(?:central|north|south|east|west|northeast|northwest|southeast|southwest)-\d{1,2}", ("aws", "alibaba", "huawei")),
    # Google Cloud's shape, which no other provider uses: me-central2, europe-west1.
    (r"(?:africa|asia|australia|europe|me|northamerica|southamerica|us)-"
     r"(?:central|north|south|east|west|northeast|northwest|southeast|southwest)\d{1,2}", ("gcp",)),
    # Alibaba Cloud's mainland China regions.
    (r"cn-(?:beijing|chengdu|fuzhou|guangzhou|hangzhou|heyuan|hongkong|huhehaote|nanjing|qingdao|shanghai|"
     r"shenzhen|wuhan|wulanchabu|zhangjiakou)", ("alibaba",)),
)

# Region IDs with a shape only one provider uses. Saudi IDs from the tables above are added automatically.
# These lists only find hints: an ID missing here is a missed hint, never a wrong in-Kingdom claim, because
# only LIVE_SAUDI_REGIONS can place data in the Kingdom.
REGION_IDS = {
    "oracle": (
        "me-dubai-1", "me-abudhabi-1", "il-jerusalem-1", "af-johannesburg-1", "eu-frankfurt-1", "eu-amsterdam-1",
        "eu-zurich-1", "eu-paris-1", "eu-marseille-1", "eu-milan-1", "eu-stockholm-1", "eu-madrid-1",
        "uk-london-1", "uk-cardiff-1", "us-ashburn-1", "us-phoenix-1", "us-sanjose-1", "us-chicago-1",
        "ca-toronto-1", "ca-montreal-1", "mx-queretaro-1", "mx-monterrey-1", "sa-saopaulo-1", "sa-vinhedo-1",
        "sa-santiago-1", "ap-mumbai-1", "ap-hyderabad-1", "ap-singapore-1", "ap-tokyo-1", "ap-osaka-1",
        "ap-seoul-1", "ap-chuncheon-1", "ap-sydney-1", "ap-melbourne-1",
    ),
    "tencent": (
        "ap-singapore", "ap-hongkong", "ap-tokyo", "ap-seoul", "ap-mumbai", "ap-bangkok", "ap-jakarta",
        "eu-frankfurt", "na-ashburn", "na-siliconvalley", "na-toronto", "sa-saopaulo",
    ),
    "azure": (
        "uaenorth", "uaecentral", "qatarcentral", "israelcentral", "southafricanorth", "northeurope", "westeurope",
        "uksouth", "ukwest", "francecentral", "germanywestcentral", "switzerlandnorth", "norwayeast",
        "swedencentral", "polandcentral", "italynorth", "spaincentral", "eastus", "eastus2", "westus", "westus2",
        "westus3", "centralus", "northcentralus", "southcentralus", "canadacentral", "canadaeast", "brazilsouth",
        "mexicocentral", "centralindia", "southindia", "westindia", "eastasia", "southeastasia", "japaneast",
        "japanwest", "koreacentral", "australiaeast", "australiasoutheast",
    ),
}

# Vercel's function regions. Read only in vercel.json, because codes this short mean other things elsewhere.
VERCEL_REGIONS = (
    "arn1", "bom1", "cdg1", "cle1", "cpt1", "dub1", "fra1", "gru1", "hkg1", "hnd1", "iad1", "icn1", "kix1",
    "lhr1", "pdx1", "sfo1", "sin1", "syd1",
)

# Words that name a provider of the shared AWS shape: AWS_REGION, boto3, s3.amazonaws.com, ALIBABA_CLOUD_REGION_ID.
# Compared with the words of a line, split at every separator and camelCase boundary.
AWS_SHAPE_PROVIDER_WORDS = {
    "aws": ("aws", "amazonaws", "boto3", "botocore", "s3", "rds", "dynamodb", "elasticache"),
    "alibaba": ("alibaba", "alibabacloud", "alicloud", "aliyun", "aliyuncs", "oss2"),
    "huawei": ("huawei", "huaweicloud", "myhuaweicloud"),
}

# Connection strings with these schemes point at a database or cache. Compared lower-case, ignoring a driver or
# variant after +, as in postgresql+psycopg2:// and mongodb+srv://.
DATASTORE_URL_SCHEMES = (
    "postgres", "postgresql", "mysql", "mariadb", "mssql", "sqlserver", "oracle", "mongodb", "redis", "rediss",
    "cockroachdb", "clickhouse", "cassandra", "couchbase", "couchbases", "neo4j", "memcached",
)

# URIs with these schemes name a bucket or storage container right after the ://: s3://signups/daily, gs://exports.
OBJECT_STORAGE_URL_SCHEMES = ("s3", "s3a", "s3n", "gs", "abfs", "abfss", "wasb", "wasbs", "oss", "obs", "cos")

# A host ending in one of these is a storage or database service whatever the scheme, even with no region in it.
STORAGE_HOST_SUFFIXES = (
    "s3.amazonaws.com", "rds.amazonaws.com", "cache.amazonaws.com", "storage.googleapis.com",
    "firebasestorage.googleapis.com", "firebaseio.com", "firebasedatabase.app", "core.windows.net",
    "database.windows.net", "database.azure.com", "documents.azure.com", "redis.cache.windows.net", "mongodb.net",
    "supabase.co", "digitaloceanspaces.com", "r2.cloudflarestorage.com",
)

# Hosts in these domains say nothing about where data lives: they only resolve inside one machine, container
# network or cluster (host.docker.internal, redis.default.svc.cluster.local), or they're placeholders
# (db.example.com). Loopback and unspecified addresses (127.0.0.1, 0.0.0.0) and hosts with no dot in them
# (localhost, a docker-compose service called db) don't count either.
NON_LOCATING_DOMAINS = (
    "localhost", "local", "localdomain", "internal", "example", "test", "invalid", "example.com", "example.org",
    "example.net",
)

# A value under a name ending like this is a database host: DB_HOST, PGHOST, REDIS_HOST. Names are compared
# lower-case with spaces, _ - and . removed.
DATASTORE_HOST_NAME_ENDINGS = (
    "dbhost", "databasehost", "pghost", "postgreshost", "postgresqlhost", "mysqlhost", "mongohost", "mongodbhost",
    "redishost", "dbserver", "databaseserver", "dbendpoint", "databaseendpoint",
)

# A literal value under a name ending like this names a storage resource: S3_BUCKET=signups, bucket = "signups".
# TOKEN_BUCKET_SIZE and bucket_count don't end like this, so they aren't read as storage.
STORAGE_RESOURCE_NAME_ENDINGS = (
    "bucket", "bucketname", "storageaccount", "storageaccountname", "sqlinstance", "instanceconnectionname",
)
# A value containing any of these points somewhere else instead of naming something: ${S3_BUCKET},
# !Ref SignupsBucket, {{ .Values.bucket }}, <your-bucket>.
NOT_LITERAL_VALUE_CHARACTERS = "$!{}<>()[] \t"

# Files where an unquoted value is a literal (S3_BUCKET=signups). In code and Terraform an unquoted value is a
# variable or reference, so only quoted values count there. Matched case-insensitively against the file name.
UNQUOTED_VALUE_FILE_PATTERNS = (
    ".env", ".env.*", "*.env", "*.yaml", "*.yml", "*.ini", "*.cfg", "*.conf", "*.properties",
    "Dockerfile", "Dockerfile.*", "*.Dockerfile",
)

# A line starting with one of these is a comment, and a commented-out region isn't where data lives. Markdown, where
# # starts a heading, is documentation and isn't read for storage hints at all (DOCUMENTATION_EXTENSIONS).
COMMENT_PREFIXES = ("#", "//", "/*", "<!--")

# Request headers that name the region an API call is processed in, not a place data is kept. Azure's AI services
# take their resource's region in Ocp-Apim-Subscription-Region: microblog's app/translate.py:12 sends post text to the
# Translator in westus. Such a line is still a storage hint with a region outside the Kingdom, but the data is sent
# there to be processed, and Agent 4's sentences say "sent to", never "kept at".
# storage.is_api_region_header matches these case-insensitively, as a quoted key or a header name on the line.
API_REGION_HEADERS = ("Ocp-Apim-Subscription-Region",)


# ---------------------------------------------------------------------------
# sdks.py: third-party services a repo depends on
# ---------------------------------------------------------------------------

# A dependency is an SDK only if it's listed here (E3), under its normalised name: a PyPI name lower-case with each
# run of - _ . turned into -, an npm name lower-case as written. The value is purpose_guess. "unknown" marks a
# third-party service outside the other purposes, and it is final: nothing upgrades it, the LLM included. Frameworks,
# ORMs, database drivers and local session or auth libraries (flask-login, next-auth, passport) are never listed.
PACKAGE_PURPOSES = {
    # analytics
    "mixpanel": "analytics", "mixpanel-browser": "analytics", "posthog": "analytics", "posthog-js": "analytics",
    "posthog-node": "analytics", "amplitude-analytics": "analytics", "@amplitude/analytics-browser": "analytics",
    "segment-analytics-python": "analytics", "@segment/analytics-next": "analytics", "react-ga4": "analytics",
    "@vercel/analytics": "analytics",
    # payments
    "stripe": "payments", "@stripe/stripe-js": "payments", "braintree": "payments", "checkout-sdk": "payments",
    "adyen": "payments", "@adyen/api-library": "payments", "paypalrestsdk": "payments", "@paypal/paypal-js": "payments",
    # cloud_storage
    "boto3": "cloud_storage", "aws-sdk": "cloud_storage", "@aws-sdk/client-s3": "cloud_storage",
    "google-cloud-storage": "cloud_storage", "@google-cloud/storage": "cloud_storage",
    "azure-storage-blob": "cloud_storage", "@azure/storage-blob": "cloud_storage", "firebase-admin": "cloud_storage",
    "firebase": "cloud_storage", "supabase": "cloud_storage", "@supabase/supabase-js": "cloud_storage",
    "cloudinary": "cloud_storage", "oss2": "cloud_storage",
    # auth: external identity providers only
    "auth0-python": "auth", "@auth0/auth0-react": "auth", "@auth0/nextjs-auth0": "auth", "okta": "auth",
    "@clerk/nextjs": "auth", "amazon-cognito-identity-js": "auth", "msal": "auth", "@azure/msal-browser": "auth",
    # communications: email, SMS, chat and push
    "twilio": "communications", "sendgrid": "communications", "@sendgrid/mail": "communications",
    "mailgun.js": "communications", "postmarker": "communications", "postmark": "communications",
    "vonage": "communications", "@vonage/server-sdk": "communications", "slack-sdk": "communications",
    "resend": "communications",
    # third-party services outside those purposes
    "openai": "unknown", "anthropic": "unknown", "@anthropic-ai/sdk": "unknown", "sentry-sdk": "unknown",
    "@sentry/node": "unknown", "@sentry/react": "unknown", "algoliasearch": "unknown",
    # Saudi and Gulf payment providers. Each name was checked: the registry entry is published or
    # maintained from the vendor's own domain or GitHub organisation, or the vendor's docs name the package.
    # Community packages under a vendor's name (react-native-hyperpay-sdk, tabby-web-sdk, pypaytabs) are left out
    # on purpose, and so is anything unconfirmed: a missing name costs a missed SDK, never a false alarm.
    "moyasar": "payments",  # PyPI (author Moyasar, developers@moyasar.com) and npm (maintainer moyasar); github.com/moyasar
    "react-native-moyasar-sdk": "payments",  # npm, "Official React Native Moyasar SDK", maintainer moyasar
    "@tap-payments/checkout-v2": "payments",  # npm, published from tap.company accounts
    "@tap-payments/card-web": "payments",  # npm, published from tap.company accounts
    "@tap-payments/card-sdk": "payments",  # npm, published from tap.company accounts
    "@tap-payments/gosell": "payments",  # npm, published from tap.company accounts
    "@tap-payments/gosell-sdk-react-native": "payments",  # npm, published from tap.company accounts
    "tabby-react-native-sdk": "payments",  # npm, maintainer npm-repo@tabby.ai; listed at docs.tabby.ai (mobile SDKs)
    "tamara-sdk": "payments",  # npm, maintainer tech-tool@tamara.co; listed at docs.tamara.co/docs/other-sdks
    "paytabs_pt2": "payments",  # npm, integration@paytabs.com; github.com/paytabscom/paytabs-nodejs-package
    "@paytabs/react-native-paytabs": "payments",  # npm, paytabs.com maintainers; github.com/paytabscom
    "@paytabs/react-native-clickpay": "payments",  # npm, integration@paytabs.com; github.com/paytabscom (ClickPay)
    "paytabs-ionic-native": "payments",  # npm, paytabs.com maintainers; github.com/paytabscom/paytabs-ionic-native
    "com.paytabs.cordova.plugin": "payments",  # npm, integration@paytabs.com
    "myfatoorah-javascript": "payments",  # npm, apps@myfatoorah.com
    "myfatoorah-reactnative": "payments",  # npm, apps@myfatoorah.com
    "cordova-plugin-myfatoorah": "payments",  # npm, apps@myfatoorah.com
    "@geideasdk/payment-sdk-react-native": "payments",  # npm, published from geidea.net
    "@telrsdk/rn-telr-sdk": "payments",  # npm, telr.com maintainers; github.com/Telr-PG
    "@network-international/react-native-ngenius": "payments",  # npm, network.global maintainers; github.com/network-international
}

# Requirement files: any *requirements*.txt, and any .txt directly inside a requirements/ folder (requirements/base.txt).
REQUIREMENTS_FILE_PATTERNS = ("*requirements*.txt",)
REQUIREMENTS_FOLDER = "requirements"

# A dependency group, extra, Pipfile category or requirements file is test-only when its name, split at - _ and .,
# contains one of these words: [tool.poetry.group.test.dependencies], a "tests" extra, requirements-test.txt.
TEST_GROUP_WORDS = ("test", "tests", "testing")

# pyproject.toml: tables whose keys are package names (Poetry's [tool.poetry.group.NAME.dependencies] too), tables
# whose keys are groups holding arrays of requirements, and single keys holding such an array.
PYPROJECT_PACKAGE_TABLES = ("tool.poetry.dependencies", "tool.poetry.dev-dependencies")
PYPROJECT_GROUP_TABLES = ("project.optional-dependencies", "dependency-groups", "tool.pdm.dev-dependencies")
PYPROJECT_ARRAY_KEYS = {"project": "dependencies", "tool.uv": "dev-dependencies"}

# setup.py's setup(...) call and setup.cfg's [options] section: the key listing dependencies, the key mapping extras to
# lists of them (setup.cfg keeps extras in [options.extras_require]), and the test-only key, which is skipped.
SETUP_REQUIRES_KEY = "install_requires"
SETUP_EXTRAS_KEY = "extras_require"
SETUP_TESTS_KEY = "tests_require"
SETUP_CFG_OPTIONS_SECTION = "options"
SETUP_CFG_EXTRAS_SECTION = "options.extras_require"

# Pipfile tables that aren't package categories. [packages], [dev-packages] and any other table list packages.
PIPFILE_OTHER_TABLES = ("source", "requires", "scripts", "pipenv")

# package.json objects that list dependencies.
PACKAGE_JSON_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


# ---------------------------------------------------------------------------
# fields.py: personal-data column names
# ---------------------------------------------------------------------------

# A .py file is read as a SQLAlchemy model or Alembic migration only if it contains one of these.
SQLALCHEMY_FILE_MARKERS = ("sqlalchemy", "db.Model", "db.Column", "mapped_column", "alembic")

# Terms are written in snake_case. Matching ignores case, separators and digits, so national_id also
# matches nationalId, NationalID and national-id. Arabic terms also ignore the hamza forms of alef,
# ة/ه, ى/ي and a leading ال. An English name must END with a term: contact_email is reported, while
# email_verified and keys like user_id or address_id are not. An Arabic name only has to contain a
# term, because Arabic puts the owner after the thing owned (جوال_ولي_الأمر, the guardian's mobile).

# The name can only mean personal data: confidence "high" wherever it appears.
DEFINITE_TERMS = (
    # Contact details
    "email", "email_address", "e_mail", "phone", "phone_number", "phone_no", "mobile_number", "mobile_no",
    "mobile_phone", "cell_phone", "cellphone", "telephone", "msisdn", "whatsapp_number", "jawal", "jawwal",
    # Identity documents, Saudi and international
    "national_id", "national_id_number", "natid", "civil_id", "civil_registry_number", "iqama", "iqama_number",
    "iqama_no", "iqama_id", "border_number", "hawiya", "hawiyah", "passport", "passport_number", "passport_no",
    "driving_license", "driving_licence", "driver_license", "drivers_license", "ssn", "social_security_number",
    # Birth dates and names
    "date_of_birth", "birth_date", "birthdate", "birthday", "dob",
    "first_name", "last_name", "full_name", "middle_name", "family_name", "given_name", "surname",
    # Home addresses and bank or card details
    "home_address", "street_address", "national_address", "iban", "bank_account_number", "card_number",
    "credit_card_number", "cvv",
    # Arabic
    "رقم_الهوية", "الهوية_الوطنية", "رقم_الهوية_الوطنية", "السجل_المدني", "رقم_السجل_المدني", "رقم_الإقامة",
    "جواز_السفر", "رقم_الجواز", "البريد_الإلكتروني", "الإيميل", "رقم_الجوال", "الجوال", "رقم_الهاتف",
    "الهاتف", "تاريخ_الميلاد", "الاسم_الكامل", "الاسم_الأول", "اسم_العائلة", "الآيبان", "رقم_الآيبان",
    "العنوان_الوطني",
)

# Sensitive data: definite, and still reported as a yes/no flag (has_disability), because there the
# flag itself is the sensitive fact.
SENSITIVE_TERMS = (
    "religion", "ethnicity", "blood_type", "blood_group", "disability", "diagnosis", "medical_history",
    "medical_condition", "chronic_disease", "pregnant", "pregnancy", "criminal_record", "fingerprint",
    "فصيلة_الدم", "الديانة",
)

# Health Data on a person's record.
# The Law's Article 1(13) defines Health Data as any Personal Data related to an individual's health condition --
# physical, mental or psychological -- or to the Health Services they received, and 1(14) names those services:
# preventive, curative, rehabilitative and hospitalizing services, and the provision of medications. Each word below
# names one part of those two definitions, in English and in the official Arabic text's own vocabulary, and the last
# English group is where Health Data is kept, from LAW 23(1): "Health Data, including medical files". None was taken
# from a scanned repo's columns.
#
# Every one of these words can also describe something that is not a person -- a crop's disease, a pet's vaccination,
# an insurance plan's therapy cover -- so each counts only on a person's record: "high" there ("medium" hashed or
# encrypted), never reported anywhere else, flags (has_allergy) included. None of them makes a record a person's. The
# Sensitive Data terms above stay definite, as they were.
#
# Considered and left out: health, medical and condition alone (a service's health check, terms and conditions);
# health_status (a customer-success score, on a customer's record); admission and discharge (university admissions);
# drug (ambiguous, and on a person often drug use); procedure, test and lab_result (too generic); measurements such as
# blood_pressure, weight or bmi; named conditions such as diabetes or hypertension; and التأهيل, which also means a
# professional qualification. result, systolic, diastolic, number and gmail are tuning (the user's decision). Genetic
# Data, Art. 1(12), is Sensitive Data too and has no terms yet: a known gap (STATUS.md).
HEALTH_TERMS = (
    # a health condition
    "health_condition", "health_conditions",
    # physical, mental or psychological conditions
    "disease", "diseases", "illness", "illnesses", "symptom", "symptoms", "allergy", "allergies",
    "injury", "injuries", "disorder", "disorders", "mental_health",
    # preventive services
    "vaccination", "vaccinations", "vaccinated", "vaccine", "vaccines", "immunization", "immunisation",
    # curative services
    "treatment", "treatments", "therapy", "therapies", "surgery", "surgeries", "prescription", "prescriptions",
    # rehabilitative services
    "rehabilitation",
    # hospitalizing services
    "hospitalization", "hospitalisation",
    # the provision of medications
    "medication", "medications", "medicine", "medicines",
    # where Health Data is kept
    "medical_record", "medical_records", "health_record", "health_records", "medical_file", "medical_files",
    # Arabic, in the official text's vocabulary
    "الحالة_الصحية", "المرض", "الأمراض", "الأعراض", "الحساسية", "الإصابة", "الإعاقة", "الصحة_النفسية",
    "التطعيم", "التطعيمات", "اللقاح", "العلاج", "الوصفة_الطبية", "التنويم", "الدواء", "الأدوية",
    "الملف_الطبي", "السجل_الطبي",
)

# The name usually means personal data: "medium" on a person's record, "low" anywhere else.
PROBABLE_TERMS = (
    "id_number", "id_no", "identity_number", "nid", "tax_id", "tax_number", "license_number", "licence_number",
    "account_number", "bank_account", "mobile", "tel", "contact_number", "whatsapp", "ip_address", "device_id",
    "advertising_id", "username", "user_name", "birth_year", "nationality", "marital_status",
    "الهوية", "الإقامة", "رقم_الحساب", "الجنسية",
)

# The name often isn't personal data: "low" on a person's record, not reported anywhere else.
BROAD_TERMS = (
    "name", "address", "address_line", "city", "country", "district", "neighborhood", "neighbourhood", "street",
    "postal_code", "postcode", "zip_code", "zipcode", "gender", "sex", "age", "title", "photo", "avatar",
    "picture", "location", "latitude", "longitude", "lat", "lng", "geolocation", "ip", "salary", "income",
    "الاسم", "العنوان", "المدينة", "الحي", "الجنس", "الصورة",
)

# A column is on a person's record when its class or table name contains one of these. English plurals
# ending in s count; Arabic plurals are listed, and Arabic names ignore the article and hamza forms as above.
# A record whose own columns include a "high" name (email, national_id) is a person's whatever it's called;
# fields.py applies that rule.
PERSON_RECORD_WORDS = (
    "user", "customer", "client", "member", "account", "profile", "person", "people", "patient", "employee",
    "staff", "student", "driver", "rider", "passenger", "guest", "tenant", "subscriber", "applicant",
    "beneficiary", "contact", "lead", "recipient", "citizen", "resident", "candidate", "buyer", "parent",
    "guardian", "doctor", "donor", "traveler", "traveller", "attendee", "participant", "owner", "visitor",
    # Arabic, singular and plural
    "مستخدم", "مستخدمون", "مستخدمين", "شخص", "أشخاص", "عميل", "عملاء", "زبون", "زبائن", "عضو", "أعضاء",
    "حساب", "حسابات", "ملف_شخصي", "ملفات_شخصية", "مريض", "مرضى", "مشترك", "مشتركون", "مشتركين",
    "جهة_اتصال", "جهات_اتصال", "موظف", "موظفون", "موظفين", "متقدم", "متقدمون", "متقدمين", "مواطن",
    "مواطنون", "مواطنين", "مقيم", "مقيمون", "مقيمين", "طالب", "طلاب", "مستفيد", "مستفيدون", "مستفيدين",
    "ولي_أمر", "أولياء_أمور",
)

# After a term, these mean the value is stored transformed (email_hash): reported one level lower. A
# broad term stored transformed isn't reported.
TRANSFORM_WORDS = (
    "hash", "hashed", "digest", "encrypted", "enc", "cipher", "ciphertext", "masked", "normalized", "normalised",
)

# A name starting with one of these is a yes/no flag (is_mobile, has_email) and isn't reported, unless
# the rest of the name is a sensitive term.
FLAG_WORDS = ("is", "has")


# ---------------------------------------------------------------------------
# consent.py: evidence that a repo asks for, checks, stores or publishes consent
# ---------------------------------------------------------------------------

# Searched for in every file consent.py reads, and always returned as searched_for (C6), in this order. Matching
# ignores case and treats _, - and camelCase boundaries as spaces, so tos_accepted also matches tosAccepted and
# TOS-ACCEPTED. English terms match whole words; those in CONSENT_TERMS_WITH_ENDINGS also take an ending (consents,
# agreed). Arabic terms match inside longer words, because Arabic attaches prefixes (وأوافق), and ignore the hamza
# forms of alef, ة/ه and ى/ي. موافق and موافقة are left out on purpose: they also label OK buttons and approval
# steps, so they would fire on ordinary admin code.
CONSENT_TERMS = (
    "consent", "opt_in", "agree", "tos_accepted", "privacy_policy", "terms",
    "أوافق", "سياسة الخصوصية", "الشروط والأحكام", "شروط وأحكام", "شروط الاستخدام",
)
CONSENT_TERMS_WITH_ENDINGS = ("consent", "agree")
# Terms that name a notice rather than consent itself. A line matching only these is policy_doc unless it asks,
# checks or stores.
CONSENT_NOTICE_TERMS = ("privacy_policy", "terms", "سياسة الخصوصية", "الشروط والأحكام", "شروط وأحكام", "شروط الاستخدام")

# Legal and documentation files aren't read for consent (E5) or storage hints (E6): an Apache-2.0 LICENSE says "TERMS
# AND CONDITIONS" and "agreed to in writing", a README's "add a consent step" is a plan, not code, and a deployment
# guide's example DATABASE_URL is an illustration, not where data lives (flask-base's docs/deploy.md:149).
# paths.is_documentation is the one rule: a file is skipped when its extension is one of these (requirements files
# excepted), or when its name before the first dot is one of the names, alone or followed by - or _ (LICENSE,
# LICENSE-MIT), with no extension or one of these. Compared lower-case.
DOCUMENTATION_EXTENSIONS = (".md", ".markdown", ".rst", ".adoc", ".txt")
DOCUMENTATION_FILE_NAMES = ("license", "licence", "copying", "notice")

# Comment syntax by file type (E5), matched case-insensitively against the file name: (patterns, line markers, block
# (start, end) pairs). A # starts a comment only at the start of a line or after whitespace, // never straight after
# a colon (https://shop.sa/terms), and a marker inside quotes never counts, except in markup, where apostrophes are
# ordinary text. Python files are parsed with ast, which drops comments and docstrings; their row is used only when
# a file can't be parsed. A file matching no row has no comments (JSON, CSV).
CONSENT_COMMENT_SYNTAX = (
    (("*.py",), ("#",), ()),
    (("*.env", ".env", ".env.*", "*.yaml", "*.yml", "*.toml", "*.txt", "*.cfg", "*.ini", "*.conf", "Pipfile", "Gemfile",
      "Dockerfile", "Dockerfile.*", "*.Dockerfile", "*.sh", "*.rb"), ("#",), ()),
    (("*.js", "*.jsx", "*.mjs", "*.cjs", "*.ts", "*.tsx", "*.java", "*.kt", "*.swift", "*.go", "*.dart", "*.cs", "*.rs"),
     ("//",), (("/*", "*/"),)),
    (("*.tf", "*.tfvars", "*.php"), ("#", "//"), (("/*", "*/"),)),
    (("*.sql",), ("--",), (("/*", "*/"),)),
    (("*.html", "*.htm", "*.jinja", "*.jinja2", "*.j2", "*.njk", "*.twig", "*.hbs", "*.handlebars", "*.mustache", "*.vue",
      "*.svelte", "*.xml"), (), (("<!--", "-->"), ("{#", "#}"))),
)

# Files that render a UI. A consent line in one is ui_prompt when it names consent itself (consent, agree, أوافق) or
# sits in a form; a line naming only a notice, such as a footer link to the privacy policy, is policy_doc.
CONSENT_UI_FILE_PATTERNS = (
    "*.html", "*.htm", "*.jinja", "*.jinja2", "*.j2", "*.njk", "*.twig", "*.hbs", "*.handlebars", "*.mustache", "*.vue",
    "*.svelte", "*.jsx", "*.tsx",
)
# A line is in a form when it's inside one of FORM_CONTAINER_TAGS, which can span lines, or opens one of FORM_TAGS
# (<Checkbox> too). Case-insensitive.
FORM_CONTAINER_TAGS = ("form", "label")
FORM_TAGS = ("form", "label", "input", "select", "textarea", "button", "option", "checkbox", "switch", "toggle")

# A template named like one of these, with case and separators ignored, is a policy page: one fact, so only its first
# consent line is reported, as policy_doc. An index page takes its folder's name (privacy/index.html). Components
# (.jsx, .tsx, .vue, .svelte) are never policy pages, because a Terms.tsx can be the checkbox inside a form.
POLICY_PAGE_NAMES = (
    "privacy", "privacy policy", "privacy notice", "terms", "terms of service", "terms of use", "terms and conditions",
    "tos", "legal", "cookie policy", "cookies",
)
POLICY_PAGE_FILE_PATTERNS = (
    "*.html", "*.htm", "*.jinja", "*.jinja2", "*.j2", "*.njk", "*.twig", "*.hbs", "*.handlebars", "*.mustache",
)
INDEX_PAGE_STEMS = ("index",)

# De-duplication rule 1 outside Python: a line matching one of these imports code, so a consent word on it only names
# something reported where it's defined (import ConsentBanner from "./ConsentBanner", require("cookie-consent")).
IMPORT_LINE_PATTERNS = (
    r"^\s*import\b", r"^\s*export\b.*\bfrom\b", r"\brequire\s*\(", r"^\s*require(?:_relative)?\s+['\"]",
    r"^\s*use\s+[\w\\]+.*;\s*$",
)

# De-duplication rule 2: ORM calls that link to another table. A consent word inside one, or on the attribute it's
# assigned to, only points at a table reported where it's defined. Compared with the called name (db.relationship).
ORM_LINK_CALLS = ("relationship", "backref", "ForeignKey", "association_proxy", "OneToOneField", "ManyToManyField")

# A class is a model, and every consent word in it storage, when a base is named like one of these (db.Model,
# models.Model, Base) or its body sets MODEL_TABLE_ATTRIBUTE or calls one of MODEL_BODY_CALLS.
MODEL_BASE_NAMES = ("Model", "Base", "DeclarativeBase")
MODEL_TABLE_ATTRIBUTE = "__tablename__"
MODEL_BODY_CALLS = ("Column", "mapped_column")
# Calls whose arguments are storage: tables and columns defined outside a model class (Alembic, SQLAlchemy Core,
# Django migrations), and object storage, where consent receipts go. A call to a model class in the repo is storage
# too, and so is a value under a name in STORAGE_RESOURCE_NAME_ENDINGS (GCS_BUCKET=consent-receipts).
STORAGE_CALLS = (
    "create_table", "add_column", "Table", "Column", "mapped_column", "CreateModel", "AddField",
    "bucket", "Bucket", "blob", "put_object", "upload_file", "upload_fileobj", "upload_blob", "upload_from_string",
    "upload_from_filename",
)
# Calls that reject a request, so a consent word in their arguments is part of a check: abort(400, "consent required").
REJECTION_CALLS = ("abort",)

# server_check outside Python, deliberately narrow. In these JavaScript and TypeScript files, an if is a server_check
# when its condition, on one line, names consent and checks that it's missing (one of JS_MISSING_PATTERNS), and its
# body rejects the request (one of JS_REJECTION_PATTERNS). The if line and the body lines that reject are labelled.
# Components (.jsx, .tsx) are UI files and never hold one: a check there runs in the browser and enforces nothing.
SCRIPT_CHECK_FILE_PATTERNS = ("*.js", "*.mjs", "*.cjs", "*.ts", "*.mts", "*.cts")
# !consent, consent !== true, consent == null, consent === false
JS_MISSING_PATTERNS = (r"!(?!=)", r"!==?", r"==?=\s*(?:false|null|undefined)\b")
# A bare return isn't one: browser code returns early from a form handler too.
JS_REJECTION_PATTERNS = (
    r"\bthrow\b",  # throw new Error("consent required"), ctx.throw(400)
    r"\.(?:status|sendStatus|code)\(\s*4\d\d\s*\)",  # res.status(400), res.sendStatus(403), reply.code(422)
    r"\berror[\"']?\s*:",  # NextResponse.json({ error: "..." }), return { error: "..." } from a server action
    r"\breturn\s+(?:res|reply|ctx|response|next|NextResponse|Response|new\s+(?:Next)?Response)\b",  # return res.redirect(...)
)
# Environment reads are removed from a condition before looking for consent: if (!process.env.CONSENT_API_KEY) throw
# checks configuration, not consent.
JS_ENV_READ_PATTERN = r"(?:process|import\.meta)\.env(?:\.\w+|\[[^\]]*\])"


# ---------------------------------------------------------------------------
# endpoints.py: Flask routes that collect data
# ---------------------------------------------------------------------------

# A .py file is read for routes only when it imports flask or a Flask extension (flask_login, flask_restx). FastAPI,
# Sanic and aiohttp write routes in the same @app.post("/signup") shape, and those routes aren't Flask's. A route
# decorator in any other file is logged as a WARNING rather than passed over: a Flask routes file that imports only its
# blueprint (from app.api import bp, as the Flask Mega-Tutorial's app/api/tokens.py does) is missed too.
FLASK_MODULE = "flask"
FLASK_EXTENSION_PREFIX = "flask_"
FLASK_REQUEST = "request"

# Route decorators, by the name called on an app or blueprint, with the method each accepts. route() takes its methods
# from ROUTE_METHODS_KEYWORD, upper-cased as Flask does, and accepts ROUTE_DEFAULT_METHODS without it. Flask adds HEAD and
# OPTIONS itself; they carry no input.
ROUTE_DECORATOR_METHODS = {"route": None, "get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE"}
ROUTE_METHODS_KEYWORD = "methods"
ROUTE_DEFAULT_METHODS = ("GET",)
# A route's path starts with its blueprint's url_prefix: the one register_blueprint(bp, url_prefix=...) gives, or else the
# one Blueprint(..., url_prefix=...) gives. A blueprint registered on another blueprint adds that one's prefix too, and one
# registered twice serves its routes under both. Imports are followed across files to tell which blueprint a route or a
# registration names.
BLUEPRINT_CLASSES = ("Blueprint",)
FLASK_APP_CLASSES = ("Flask",)
REGISTER_BLUEPRINT_CALL = "register_blueprint"
URL_PREFIX_KEYWORD = "url_prefix"
# Calls that register routes without a decorator: add_url_rule (class-based views) and Flask-RESTful's add_resource.
# They aren't read, so each is logged as a WARNING, and so is a route decorator on a class (Flask-RESTX, flask-smorest).
UNREAD_ROUTE_CALLS = ("add_url_rule", "add_resource")

# E4: a route accepting one of these is a collection endpoint whatever its handler reads. A handler that accepts any of
# them is reported under these methods only, so methods=["GET", "POST"] gives POST: the GET branch renders the form.
COLLECTION_METHODS = ("POST", "PUT", "PATCH")
# E4: a handler that accepts none of COLLECTION_METHODS is a collection endpoint when it reads request input, but not when
# every read is one of these keys, read straight off request input (request.args.get("page")). They say where to start,
# how much to show and in what order, not anything about a person, so GET /explore?page=2 lists rather than collects.
# Matched exactly as the code writes them, so perPage keeps its route: an unlisted spelling errs toward reporting. Never
# applied to POST, PUT or PATCH, which collect by their method: microblog's POST /auth/login reads only next while it
# takes a password through a form, and dropping it would lose the route that matters most.
PAGINATION_KEYS = ("page", "per_page", "limit", "offset", "since", "until", "sort", "order", "next", "cursor")

# Request input on flask.request: the query string, form, JSON body, uploaded files and raw body. A handler that reads
# any of them is a collection endpoint whatever its method (E4). Headers, cookies and the session aren't here: reading
# Authorization or a session cookie identifies the caller rather than collecting a field.
REQUEST_INPUT_ATTRIBUTES = ("form", "args", "values", "json", "files", "data", "stream")
REQUEST_INPUT_METHODS = ("get_json", "get_data")
# Methods that read one key: request.form.get("email"), request.files.getlist("documents"), form.pop("csrf_token").
REQUEST_KEY_METHODS = ("get", "getlist", "pop")
# Calls that parse raw request data into keys: json.loads(request.data).
JSON_PARSE_CALLS = ("loads",)

# Decorators that require a signed-in caller, compared with the decorator's last name (auth.login_required). One counts
# only under the route decorator: above it, it protects nothing, because Flask registers the function route() is given.
# Each name was checked against the library's own documentation or sample code.
AUTH_DECORATORS = (
    # Flask-Login. Flask-HTTPAuth's auth.login_required and the Flask tutorial's own decorator share the name.
    "login_required", "fresh_login_required",
    # Flask-JWT-Extended: jwt_required in 4.x; fresh_jwt_required and jwt_refresh_token_required in 3.x.
    "jwt_required", "fresh_jwt_required", "jwt_refresh_token_required",
    # Flask-Security-Too, "Protecting Views". Its anonymous_user_required means the opposite and is left out.
    "auth_required", "auth_token_required", "http_auth_required", "roles_required", "roles_accepted",
    "permissions_required", "permissions_accepted",
    # flask-oidc. Its accept_token is left out: in 1.x a call without a token gets through unless require_token=True.
    "require_login",
    "requires_auth",  # Auth0's Flask API sample, github.com/auth0-samples/auth0-python-api-samples
    "cognito_auth_required",  # Flask-Cognito, github.com/jetbridge/flask_cognito
)
# ...unless it's called with this set to True, which lets anonymous callers through: @jwt_required(optional=True) in
# Flask-JWT-Extended, @auth.login_required(optional=True) in Flask-HTTPAuth.
AUTH_OPTIONAL_KEYWORD = "optional"


# ---------------------------------------------------------------------------
# redact.py: secrets masked the moment a finder captures a snippet
# ---------------------------------------------------------------------------

REDACTED = "[REDACTED]"

# Token formats that are secret wherever they appear, whatever they're called.
SECRET_TOKEN_PATTERNS = (
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",                                 # AWS access key ID
    r"\bgh[pousr]_[A-Za-z0-9]{36,}",                                  # GitHub token
    r"\bgithub_pat_[A-Za-z0-9_]{22,}",                                # GitHub fine-grained token
    r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}",                        # OpenAI or Anthropic API key
    r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}",                        # Stripe-style secret key
    r"\bwhsec_[A-Za-z0-9]{24,}",                                      # webhook signing secret
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}",                                # Slack token
    r"\bAIza[0-9A-Za-z_-]{35}",                                       # Google API key
    r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}",                    # SendGrid API key
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",  # JSON Web Token
    r"(?i)(?<=bearer )[A-Za-z0-9._~+/-]{16,}=*",                     # Authorization: Bearer <token>
)

# A value is secret when its name contains one of these words, compared lower-case with spaces,
# _ - and . removed: DB_PASSWORD, client_secret, "X-Api-Key", AccountKey. Upper-case environment
# variables ending in _KEY (STRIPE_KEY) count too.
SECRET_NAME_WORDS = (
    "password", "passwd", "passphrase", "pwd", "secret", "token", "apikey", "accesskey",
    "privatekey", "credential", "accountkey", "authkey", "signingkey", "encryptionkey",
    "sessionkey", "masterkey", "signature",
)

# ...unless the name ends with one of these. Then the value says where a secret lives
# (SECRETS_BUCKET, TOKEN_URL, KEY_FILE), which is evidence rather than a secret. A URL still
# loses any user:password@ part.
NOT_SECRET_NAME_ENDINGS = ("url", "uri", "host", "endpoint", "region", "bucket", "path", "file", "dir")

# An unquoted value starting like this points at a secret instead of holding one:
# ${DB_PASSWORD}, !Ref DbPassword, os.environ[...], process.env.X, var.db_password.
SECRET_REFERENCE_STARTS = ("$", "!", "os.", "process.env", "var.", "local.", "data.", "module.")

# A string at least this long that mixes upper case, lower case and digits looks generated,
# like wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY...
SECRET_SHAPE_MIN_LENGTH = 32
# ...unless this share or more of its letters sit in lowercase runs of three or more, which is how
# CamelCase names and file paths look. Measured: names and paths scored 0.65-0.91, while
# fewer than 2% of random 32-character keys reached even 0.5.
SECRET_SHAPE_MAX_WORD_SHARE = 0.6


# ---------------------------------------------------------------------------
# agent.py: the languages named in repo.languages
# ---------------------------------------------------------------------------

# File extension -> the language repo.languages names, compared lower-case. Data, configuration and
# documentation files have no language on purpose: package.json and requirements.txt say what a project
# depends on, not what it is written in, and naming them would make every repo look like it holds JSON.
# Extensions that two languages share (.h, .m, .r) are left out, because Agents 4 and 5 read this list to
# decide what Agent 1 could read at all: "no Python" means personal_data_fields and collection_endpoints
# were never going to find anything (EXPECTED.md, Known limits). A wrong name there is worse than a gap.
FILE_LANGUAGES = {
    ".py": "Python", ".pyi": "Python",
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript", ".tsx": "TypeScript",
    ".html": "HTML", ".htm": "HTML",
    ".css": "CSS", ".scss": "CSS", ".sass": "CSS", ".less": "CSS",
    ".sql": "SQL",
    ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".go": "Go", ".rb": "Ruby",
    ".php": "PHP", ".cs": "C#", ".swift": "Swift", ".rs": "Rust", ".dart": "Dart",
    ".scala": "Scala", ".ex": "Elixir", ".exs": "Elixir",
    ".c": "C", ".cpp": "C++", ".cc": "C++", ".cxx": "C++", ".hpp": "C++",
    ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell",
    ".vue": "Vue", ".svelte": "Svelte",
    ".tf": "Terraform", ".hcl": "Terraform",
}
