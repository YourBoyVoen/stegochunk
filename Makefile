PYTHON ?= python3

.PHONY: help install run test covers

help:
	@echo "Available targets:"
	@echo "  install  Install dependencies from requirements.txt"
	@echo "  run      Start the Streamlit app"
	@echo "  test     Run the unittest suite"
	@echo "  covers   Generate sample cover images in covers/"

install:
	$(PYTHON) -m pip install -r requirements.txt

run:
	$(PYTHON) -m streamlit run app.py

test:
	$(PYTHON) -m unittest discover -s tests -v

covers:
	$(PYTHON) tools/make_test_covers.py covers/ --count 8 --size 400
