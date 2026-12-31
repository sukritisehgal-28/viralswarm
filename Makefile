.PHONY: test lint deploy claude-key gemini-key status dashboard deal teardown
test:       ## tests use a throwaway Postgres, deleted afterwards
	scripts/test.sh
lint:
	uv run ruff check src tests
deploy:     ## PROJECT=my-project make deploy
	scripts/deploy.sh
claude-key: ## store your Claude key (the checks) in Google Secret Manager
	scripts/key.sh claude
gemini-key: ## store your Gemini key (the writer) in Google Secret Manager
	scripts/key.sh gemini
status:
	scripts/cloud.sh status
dashboard:  ## private, at http://localhost:8080
	scripts/dashboard.sh
deal:       ## the private page for creators and brands, at http://localhost:8081
	scripts/deal.sh
teardown:   ## removes everything, including recorded data
	scripts/teardown.sh
