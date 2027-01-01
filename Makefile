run:
	./start.sh
test:
	python -m unittest discover -v
eval:
	python evaluate.py
docker:
	docker compose up --build
