.PHONY: help all start stop restart status db db-stop db-reset migrate api worker frontend ui test logs

help:
	@./dev.sh help

all: start

start:
	@./dev.sh start

stop:
	@./dev.sh stop

restart:
	@./dev.sh restart

status:
	@./dev.sh status

db:
	@./dev.sh db

db-stop:
	@./dev.sh db:stop

db-reset:
	@./dev.sh db:reset

migrate:
	@./dev.sh migrate

api:
	@./dev.sh api

worker:
	@./dev.sh worker

frontend:
	@./dev.sh frontend

ui:
	@./dev.sh frontend

test:
	@./dev.sh test

logs:
	@./dev.sh logs
