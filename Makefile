.PHONY: test lint deploy claude-key status dashboard teardown
test:       ## tests use a throwaway Postgres, deleted afterwards
	scripts/test.sh
lint:
	uv run ruff check src tests
deploy:     ## PROJECT=my-project make deploy
	scripts/deploy.sh
claude-key: ## store your Claude key in Google Secret Manager and switch live leads on
	scripts/claude_key.sh
status:
	scripts/cloud.sh status
dashboard:  ## private, at http://localhost:8080
	scripts/dashboard.sh
teardown:   ## removes everything, including recorded data
	scripts/teardown.sh
